"""OpenAI API client service for chat completions

This service provides async OpenAI chat completion functionality with:
- Streaming and non-streaming responses
- Error handling and retry logic with exponential backoff
- Token usage tracking per tenant
- Configurable temperature and model parameters
- Integration with conversation state management
"""

import asyncio
import logging
import time
from typing import Any, AsyncGenerator, Optional
from uuid import UUID

import openai
from openai import AsyncOpenAI
from openai.types.chat import ChatCompletion, ChatCompletionChunk
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.utils.retry import (
    DEFAULT_BASE_DELAY,
    DEFAULT_MAX_DELAY,
    DEFAULT_MAX_RETRIES,
    _compute_backoff,
)
from app.utils.logging import get_logger, log_ai_interaction
from app.utils.metrics import record_ai_request, record_ai_token_usage

logger = get_logger(__name__)


class OpenAIClientError(Exception):
    """Base exception for OpenAI client errors"""
    pass


class OpenAIAPIError(OpenAIClientError):
    """Raised when OpenAI API call fails"""
    pass


class TokenUsageTracker:
    """
    Track token usage per tenant for monitoring and billing.
    
    In production, this should store metrics in a time-series database
    or logging system (e.g., Prometheus, CloudWatch, Datadog).
    """
    
    def __init__(self):
        self._usage_store: dict[str, dict[str, int]] = {}
    
    def track_usage(
        self,
        tenant_id: UUID,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
    ) -> None:
        """
        Record token usage for a tenant.
        
        Args:
            tenant_id: Business/tenant UUID
            model: OpenAI model name
            prompt_tokens: Number of tokens in prompt
            completion_tokens: Number of tokens in completion
            total_tokens: Total tokens used
        """
        tenant_key = str(tenant_id)
        
        if tenant_key not in self._usage_store:
            self._usage_store[tenant_key] = {
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "total_tokens": 0,
                "request_count": 0,
            }
        
        self._usage_store[tenant_key]["prompt_tokens"] += prompt_tokens
        self._usage_store[tenant_key]["completion_tokens"] += completion_tokens
        self._usage_store[tenant_key]["total_tokens"] += total_tokens
        self._usage_store[tenant_key]["request_count"] += 1

        # Emit Prometheus counters so token usage is visible on /metrics
        record_ai_token_usage(
            tenant_id=tenant_key,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
        )

        logger.info(
            f"Token usage for tenant {tenant_id}: "
            f"prompt={prompt_tokens}, completion={completion_tokens}, "
            f"total={total_tokens}, model={model}"
        )
    
    def get_usage(self, tenant_id: UUID) -> dict[str, int]:
        """
        Get token usage statistics for a tenant.
        
        Args:
            tenant_id: Business/tenant UUID
        
        Returns:
            Dictionary with usage statistics
        """
        return self._usage_store.get(str(tenant_id), {
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "request_count": 0,
        })


# Global token usage tracker instance
token_tracker = TokenUsageTracker()


class OpenAIClient:
    """
    Async OpenAI client for chat completions.
    
    Provides methods for generating AI responses with streaming and non-streaming
    modes, error handling with retry logic, and token usage tracking.
    """
    
    # Retry configuration — aligned with app.utils.retry constants
    MAX_RETRIES: int = DEFAULT_MAX_RETRIES
    BASE_RETRY_DELAY: float = DEFAULT_BASE_DELAY
    MAX_RETRY_DELAY: float = DEFAULT_MAX_DELAY
    
    def __init__(
        self,
        api_key: Optional[str] = None,
        model: Optional[str] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
    ):
        """
        Initialize OpenAI client.
        
        Args:
            api_key: OpenAI API key (defaults to settings.OPENAI_API_KEY)
            model: Model name (defaults to settings.OPENAI_MODEL)
            temperature: Temperature for response generation (defaults to settings.AI_TEMPERATURE)
            max_tokens: Maximum tokens in response (defaults to settings.AI_MAX_TOKENS)
        """
        self.api_key = api_key or settings.OPENAI_API_KEY
        
        if not self.api_key:
            raise ValueError("OpenAI API key is required")
        
        # Configure the AsyncOpenAI SDK.  The SDK internally uses httpx with
        # ServiceTimeouts.OPENAI_* values (connect=10 s, read=120 s).
        self.client = AsyncOpenAI(
            api_key=self.api_key,
            timeout=120.0,  # matches ServiceTimeouts.OPENAI_READ
            max_retries=0,  # We handle retries ourselves for structured logging
        )
        self.model = model or settings.OPENAI_MODEL
        self.temperature = temperature if temperature is not None else settings.AI_TEMPERATURE
        self.max_tokens = max_tokens if max_tokens is not None else settings.AI_MAX_TOKENS
    
    def _convert_langchain_messages_to_openai(
        self, messages: list[BaseMessage]
    ) -> list[dict[str, str]]:
        """
        Convert LangChain messages to OpenAI API format.
        
        Args:
            messages: List of LangChain BaseMessage objects
        
        Returns:
            List of message dictionaries in OpenAI format
        """
        openai_messages = []
        
        for msg in messages:
            if isinstance(msg, SystemMessage):
                openai_messages.append({"role": "system", "content": msg.content})
            elif isinstance(msg, HumanMessage):
                openai_messages.append({"role": "user", "content": msg.content})
            elif isinstance(msg, AIMessage):
                openai_messages.append({"role": "assistant", "content": msg.content})
            else:
                # Handle other message types as user messages
                openai_messages.append({"role": "user", "content": str(msg.content)})
        
        return openai_messages
    
    def _calculate_retry_delay(self, retry_count: int) -> float:
        """
        Calculate exponential backoff delay for retry.

        Delegates to :func:`app.utils.retry._compute_backoff` so the
        strategy is consistent across all external service clients.

        Args:
            retry_count: Current retry attempt number (0-indexed)

        Returns:
            Delay in seconds
        """
        return _compute_backoff(
            attempt=retry_count,
            base=self.BASE_RETRY_DELAY,
            cap=self.MAX_RETRY_DELAY,
            jitter=True,
        )
    
    def _is_retriable_error(self, error: openai.APIError) -> bool:
        """
        Determine if an API error is retriable.
        
        Args:
            error: OpenAI API error
        
        Returns:
            True if error is retriable, False otherwise
        """
        # Retry on 5xx server errors and specific 4xx errors
        if hasattr(error, "status_code"):
            status_code = error.status_code
            # Retry on server errors (5xx)
            if 500 <= status_code < 600:
                return True
            # Retry on specific client errors that might be transient
            if status_code in [408, 429]:  # Request timeout, too many requests
                return True
        
        return False
    
    async def create_chat_completion(
        self,
        messages: list[BaseMessage],
        tenant_id: UUID,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        model: Optional[str] = None,
        retry_count: int = 0,
    ) -> tuple[str, dict[str, Any]]:
        """
        Generate a chat completion (non-streaming).
        
        Args:
            messages: List of LangChain BaseMessage objects representing conversation history
            tenant_id: Business/tenant UUID for usage tracking
            temperature: Override default temperature
            max_tokens: Override default max tokens
            model: Override default model
            retry_count: Current retry attempt (internal use)
        
        Returns:
            Tuple of (response_content, metadata) where metadata includes:
                - model: Model used
                - finish_reason: Completion finish reason
                - prompt_tokens: Tokens in prompt
                - completion_tokens: Tokens in completion
                - total_tokens: Total tokens used
        
        Raises:
            OpenAIAPIError: If API call fails after retries
        """
        openai_messages = self._convert_langchain_messages_to_openai(messages)
        
        use_temperature = temperature if temperature is not None else self.temperature
        use_max_tokens = max_tokens if max_tokens is not None else self.max_tokens
        use_model = model or self.model
        
        try:
            logger.debug(
                f"Creating chat completion for tenant {tenant_id}: "
                f"model={use_model}, temperature={use_temperature}, "
                f"max_tokens={use_max_tokens}, messages={len(openai_messages)}"
            )
            
            _start = time.perf_counter()
            response: ChatCompletion = await self.client.chat.completions.create(
                model=use_model,
                messages=openai_messages,
                temperature=use_temperature,
                max_tokens=use_max_tokens,
            )
            duration_ms = (time.perf_counter() - _start) * 1000
            
            # Extract response content
            content = response.choices[0].message.content or ""
            
            # Track token usage
            usage = response.usage
            if usage:
                token_tracker.track_usage(
                    tenant_id=tenant_id,
                    model=use_model,
                    prompt_tokens=usage.prompt_tokens,
                    completion_tokens=usage.completion_tokens,
                    total_tokens=usage.total_tokens,
                )
            
            # Build metadata
            metadata = {
                "model": response.model,
                "finish_reason": response.choices[0].finish_reason,
                "prompt_tokens": usage.prompt_tokens if usage else 0,
                "completion_tokens": usage.completion_tokens if usage else 0,
                "total_tokens": usage.total_tokens if usage else 0,
            }

            # Record AI request latency in Prometheus (Requirements: 11.3)
            record_ai_request(
                tenant_id=str(tenant_id),
                model=use_model,
                duration_seconds=duration_ms / 1000.0,
            )

            # Emit structured AI interaction log (Requirements: 11.2)
            log_ai_interaction(
                logger,
                tenant_id=tenant_id,
                model=metadata["model"],
                prompt_messages=openai_messages,
                response_content=content,
                token_usage={
                    "prompt_tokens": metadata["prompt_tokens"],
                    "completion_tokens": metadata["completion_tokens"],
                    "total_tokens": metadata["total_tokens"],
                },
                finish_reason=metadata["finish_reason"],
                duration_ms=duration_ms,
            )
            
            return content, metadata
        
        except openai.RateLimitError as e:
            # Rate limit error - retry with exponential backoff
            if retry_count < self.MAX_RETRIES:
                delay = self._calculate_retry_delay(retry_count)
                logger.warning(
                    f"Rate limit hit for tenant {tenant_id}, "
                    f"retrying in {delay:.2f}s (attempt {retry_count + 1}/{self.MAX_RETRIES})"
                )
                await asyncio.sleep(delay)
                return await self.create_chat_completion(
                    messages, tenant_id, temperature, max_tokens, model, retry_count + 1
                )
            else:
                logger.error(
                    f"Rate limit error after {self.MAX_RETRIES} retries for tenant {tenant_id}: {e}"
                )
                raise OpenAIAPIError(f"Rate limit exceeded after {self.MAX_RETRIES} retries")
        
        except openai.APIConnectionError as e:
            # Connection error - retry (must be before APIError since it's a subclass)
            if retry_count < self.MAX_RETRIES:
                delay = self._calculate_retry_delay(retry_count)
                logger.warning(
                    f"Connection error for tenant {tenant_id}, "
                    f"retrying in {delay:.2f}s (attempt {retry_count + 1}/{self.MAX_RETRIES}): {e}"
                )
                await asyncio.sleep(delay)
                return await self.create_chat_completion(
                    messages, tenant_id, temperature, max_tokens, model, retry_count + 1
                )
            else:
                logger.error(
                    f"Connection error after {self.MAX_RETRIES} retries for tenant {tenant_id}: {e}"
                )
                raise OpenAIAPIError(f"Connection error after {self.MAX_RETRIES} retries")
        
        except openai.APIError as e:
            # API error - retry if retriable
            if retry_count < self.MAX_RETRIES and self._is_retriable_error(e):
                delay = self._calculate_retry_delay(retry_count)
                logger.warning(
                    f"API error for tenant {tenant_id}, "
                    f"retrying in {delay:.2f}s (attempt {retry_count + 1}/{self.MAX_RETRIES}): {e}"
                )
                await asyncio.sleep(delay)
                return await self.create_chat_completion(
                    messages, tenant_id, temperature, max_tokens, model, retry_count + 1
                )
            else:
                logger.error(
                    f"OpenAI API error after {retry_count} retries for tenant {tenant_id}: {e}"
                )
                raise OpenAIAPIError(f"OpenAI API error: {e}")
        
        except Exception as e:
            logger.error(f"Unexpected error creating chat completion for tenant {tenant_id}: {e}")
            raise OpenAIClientError(f"Failed to create chat completion: {e}")
    
    async def create_chat_completion_stream(
        self,
        messages: list[BaseMessage],
        tenant_id: UUID,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        model: Optional[str] = None,
    ) -> AsyncGenerator[str, None]:
        """
        Generate a streaming chat completion.
        
        This method returns an async generator that yields response chunks as they
        arrive from the OpenAI API. Useful for real-time UI updates.
        
        Args:
            messages: List of LangChain BaseMessage objects representing conversation history
            tenant_id: Business/tenant UUID for usage tracking
            temperature: Override default temperature
            max_tokens: Override default max tokens
            model: Override default model
        
        Yields:
            Response content chunks as they arrive
        
        Raises:
            OpenAIAPIError: If API call fails
        
        Example:
            ```python
            async for chunk in client.create_chat_completion_stream(messages, tenant_id):
                print(chunk, end="", flush=True)
            ```
        """
        openai_messages = self._convert_langchain_messages_to_openai(messages)
        
        use_temperature = temperature if temperature is not None else self.temperature
        use_max_tokens = max_tokens if max_tokens is not None else self.max_tokens
        use_model = model or self.model
        
        try:
            logger.debug(
                f"Creating streaming chat completion for tenant {tenant_id}: "
                f"model={use_model}, temperature={use_temperature}, "
                f"max_tokens={use_max_tokens}, messages={len(openai_messages)}"
            )
            
            _start = time.perf_counter()
            stream = await self.client.chat.completions.create(
                model=use_model,
                messages=openai_messages,
                temperature=use_temperature,
                max_tokens=use_max_tokens,
                stream=True,
            )
            
            # Track streaming response metadata
            full_response = ""
            finish_reason = None
            
            async for chunk in stream:
                chunk_delta = chunk.choices[0].delta
                
                if chunk_delta.content:
                    full_response += chunk_delta.content
                    yield chunk_delta.content
                
                if chunk.choices[0].finish_reason:
                    finish_reason = chunk.choices[0].finish_reason
            
            duration_ms = (time.perf_counter() - _start) * 1000

            # Note: Streaming responses don't provide token usage in the API response.
            # Emit a structured AI interaction log without token counts (Requirements: 11.2).
            log_ai_interaction(
                logger,
                tenant_id=tenant_id,
                model=use_model,
                prompt_messages=openai_messages,
                response_content=full_response,
                finish_reason=finish_reason,
                duration_ms=duration_ms,
            )
        
        except openai.RateLimitError as e:
            logger.error(f"Rate limit error in streaming completion for tenant {tenant_id}: {e}")
            raise OpenAIAPIError(f"Rate limit exceeded: {e}")
        
        except openai.APIError as e:
            logger.error(f"API error in streaming completion for tenant {tenant_id}: {e}")
            raise OpenAIAPIError(f"OpenAI API error: {e}")
        
        except openai.APIConnectionError as e:
            logger.error(f"Connection error in streaming completion for tenant {tenant_id}: {e}")
            raise OpenAIAPIError(f"Connection error: {e}")
        
        except Exception as e:
            logger.error(f"Unexpected error in streaming completion for tenant {tenant_id}: {e}")
            raise OpenAIClientError(f"Failed to create streaming chat completion: {e}")
    
    async def create_chat_completion_with_system_prompt(
        self,
        system_prompt: str,
        user_message: str,
        tenant_id: UUID,
        conversation_history: Optional[list[BaseMessage]] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        model: Optional[str] = None,
    ) -> tuple[str, dict[str, Any]]:
        """
        Convenience method to create a chat completion with system prompt and user message.
        
        This method simplifies the common pattern of setting a system prompt and user message
        with optional conversation history.
        
        Args:
            system_prompt: System message defining AI behavior
            user_message: Current user message
            tenant_id: Business/tenant UUID for usage tracking
            conversation_history: Optional previous messages for context
            temperature: Override default temperature
            max_tokens: Override default max tokens
            model: Override default model
        
        Returns:
            Tuple of (response_content, metadata)
        
        Raises:
            OpenAIAPIError: If API call fails after retries
        """
        messages: list[BaseMessage] = [SystemMessage(content=system_prompt)]
        
        if conversation_history:
            messages.extend(conversation_history)
        
        messages.append(HumanMessage(content=user_message))
        
        return await self.create_chat_completion(
            messages=messages,
            tenant_id=tenant_id,
            temperature=temperature,
            max_tokens=max_tokens,
            model=model,
        )
    
    def get_token_usage(self, tenant_id: UUID) -> dict[str, int]:
        """
        Get token usage statistics for a tenant.
        
        Args:
            tenant_id: Business/tenant UUID
        
        Returns:
            Dictionary with usage statistics
        """
        return token_tracker.get_usage(tenant_id)


def get_openai_client(
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    temperature: Optional[float] = None,
    max_tokens: Optional[int] = None,
) -> OpenAIClient:
    """
    Factory function to create an OpenAI client instance.
    
    Args:
        api_key: OpenAI API key (defaults to settings.OPENAI_API_KEY)
        model: Model name (defaults to settings.OPENAI_MODEL)
        temperature: Temperature for response generation (defaults to settings.AI_TEMPERATURE)
        max_tokens: Maximum tokens in response (defaults to settings.AI_MAX_TOKENS)
    
    Returns:
        Configured OpenAIClient instance
    """
    return OpenAIClient(
        api_key=api_key,
        model=model,
        temperature=temperature,
        max_tokens=max_tokens,
    )
