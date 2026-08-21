"""Unit tests for OpenAI client service"""

import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import openai
import httpx2
import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage


def _make_api_error(message: str = "API error", status_code: int = 500) -> openai.APIError:
    """Create a real openai.APIError instance with proper SDK v1 signature."""
    req = httpx2.Request("GET", "https://api.openai.com")
    err = openai.APIError(message, req, body=None)
    err.status_code = status_code
    return err


def _make_rate_limit_error(message: str = "Rate limit exceeded") -> openai.RateLimitError:
    """Create a real openai.RateLimitError instance with proper SDK v1 signature."""
    req = httpx2.Request("GET", "https://api.openai.com")
    resp = httpx2.Response(429, request=req)
    return openai.RateLimitError(message, response=resp, body=None)


def _make_connection_error() -> openai.APIConnectionError:
    """Create a real openai.APIConnectionError instance with proper SDK v1 signature."""
    req = httpx2.Request("GET", "https://api.openai.com")
    return openai.APIConnectionError(request=req)

from app.services.openai_client import (
    OpenAIClient,
    OpenAIAPIError,
    OpenAIClientError,
    TokenUsageTracker,
    get_openai_client,
    token_tracker,
)


@pytest.fixture
def test_tenant_id():
    """Create a test tenant ID"""
    return uuid.uuid4()


@pytest.fixture
def mock_openai_client():
    """Create OpenAI client with mocked API"""
    with patch("app.services.openai_client.AsyncOpenAI"):
        client = OpenAIClient(
            api_key="test_api_key",
            model="gpt-4-turbo-preview",
            temperature=0.7,
            max_tokens=1000,
        )
        yield client


@pytest.fixture
def sample_messages():
    """Create sample conversation messages"""
    return [
        SystemMessage(content="You are a helpful assistant."),
        HumanMessage(content="Hello, how are you?"),
        AIMessage(content="I'm doing great, thank you!"),
        HumanMessage(content="What's the weather like?"),
    ]


class TestOpenAIClientInit:
    """Test OpenAI client initialization"""

    def test_client_initialization_with_defaults(self):
        """Test client initializes with default settings"""
        with patch("app.services.openai_client.settings") as mock_settings:
            mock_settings.OPENAI_API_KEY = "test_key"
            mock_settings.OPENAI_MODEL = "gpt-4"
            mock_settings.AI_TEMPERATURE = 0.8
            mock_settings.AI_MAX_TOKENS = 2000

            client = OpenAIClient()

            assert client.api_key == "test_key"
            assert client.model == "gpt-4"
            assert client.temperature == 0.8
            assert client.max_tokens == 2000

    def test_client_initialization_with_custom_values(self):
        """Test client initializes with custom values"""
        client = OpenAIClient(
            api_key="custom_key",
            model="gpt-3.5-turbo",
            temperature=0.5,
            max_tokens=500,
        )

        assert client.api_key == "custom_key"
        assert client.model == "gpt-3.5-turbo"
        assert client.temperature == 0.5
        assert client.max_tokens == 500

    def test_client_initialization_without_api_key(self):
        """Test error when API key is missing"""
        with patch("app.services.openai_client.settings") as mock_settings:
            mock_settings.OPENAI_API_KEY = ""

            with pytest.raises(ValueError) as exc_info:
                OpenAIClient()

            assert "API key is required" in str(exc_info.value)


class TestConvertMessages:
    """Test LangChain message conversion"""

    def test_convert_system_message(self, mock_openai_client):
        """Test converting SystemMessage"""
        messages = [SystemMessage(content="You are helpful.")]
        
        result = mock_openai_client._convert_langchain_messages_to_openai(messages)
        
        assert len(result) == 1
        assert result[0]["role"] == "system"
        assert result[0]["content"] == "You are helpful."

    def test_convert_human_message(self, mock_openai_client):
        """Test converting HumanMessage"""
        messages = [HumanMessage(content="Hello!")]
        
        result = mock_openai_client._convert_langchain_messages_to_openai(messages)
        
        assert len(result) == 1
        assert result[0]["role"] == "user"
        assert result[0]["content"] == "Hello!"

    def test_convert_ai_message(self, mock_openai_client):
        """Test converting AIMessage"""
        messages = [AIMessage(content="Hi there!")]
        
        result = mock_openai_client._convert_langchain_messages_to_openai(messages)
        
        assert len(result) == 1
        assert result[0]["role"] == "assistant"
        assert result[0]["content"] == "Hi there!"

    def test_convert_mixed_messages(self, mock_openai_client, sample_messages):
        """Test converting multiple message types"""
        result = mock_openai_client._convert_langchain_messages_to_openai(sample_messages)
        
        assert len(result) == 4
        assert result[0]["role"] == "system"
        assert result[1]["role"] == "user"
        assert result[2]["role"] == "assistant"
        assert result[3]["role"] == "user"


class TestRetryLogic:
    """Test retry logic and error handling"""

    def test_calculate_retry_delay(self, mock_openai_client):
        """Test exponential backoff calculation with jitter enabled.

        Since jitter is now enabled (consistent with app.utils.retry), we
        verify that each delay falls within the expected exponential envelope
        rather than checking exact values.
        """
        with patch("app.utils.retry.random.uniform", side_effect=lambda lo, hi: hi):
            # With jitter patched to always return the max, delays should
            # match the pure-exponential formula (capped at MAX_RETRY_DELAY).
            delay_0 = mock_openai_client._calculate_retry_delay(0)
            assert delay_0 == 1.0

            delay_1 = mock_openai_client._calculate_retry_delay(1)
            assert delay_1 == 2.0

            delay_2 = mock_openai_client._calculate_retry_delay(2)
            assert delay_2 == 4.0

            # Should not exceed max delay
            delay_10 = mock_openai_client._calculate_retry_delay(10)
            assert delay_10 == mock_openai_client.MAX_RETRY_DELAY

    def test_is_retriable_error_5xx(self, mock_openai_client):
        """Test 5xx errors are retriable"""
        error = _make_api_error()
        error.status_code = 500
        
        assert mock_openai_client._is_retriable_error(error) is True

    def test_is_retriable_error_429(self, mock_openai_client):
        """Test rate limit errors are retriable"""
        error = _make_api_error()
        error.status_code = 429
        
        assert mock_openai_client._is_retriable_error(error) is True

    def test_is_retriable_error_408(self, mock_openai_client):
        """Test timeout errors are retriable"""
        error = _make_api_error()
        error.status_code = 408
        
        assert mock_openai_client._is_retriable_error(error) is True

    def test_is_not_retriable_error_4xx(self, mock_openai_client):
        """Test other 4xx errors are not retriable"""
        error = _make_api_error()
        error.status_code = 400
        
        assert mock_openai_client._is_retriable_error(error) is False


class TestTokenUsageTracker:
    """Test token usage tracking"""

    def test_track_usage(self):
        """Test recording token usage"""
        tracker = TokenUsageTracker()
        tenant_id = uuid.uuid4()
        
        tracker.track_usage(
            tenant_id=tenant_id,
            model="gpt-4",
            prompt_tokens=100,
            completion_tokens=50,
            total_tokens=150,
        )
        
        usage = tracker.get_usage(tenant_id)
        assert usage["prompt_tokens"] == 100
        assert usage["completion_tokens"] == 50
        assert usage["total_tokens"] == 150
        assert usage["request_count"] == 1

    def test_track_multiple_requests(self):
        """Test cumulative usage tracking"""
        tracker = TokenUsageTracker()
        tenant_id = uuid.uuid4()
        
        # First request
        tracker.track_usage(tenant_id, "gpt-4", 100, 50, 150)
        # Second request
        tracker.track_usage(tenant_id, "gpt-4", 200, 100, 300)
        
        usage = tracker.get_usage(tenant_id)
        assert usage["prompt_tokens"] == 300
        assert usage["completion_tokens"] == 150
        assert usage["total_tokens"] == 450
        assert usage["request_count"] == 2

    def test_get_usage_nonexistent_tenant(self):
        """Test getting usage for tenant with no history"""
        tracker = TokenUsageTracker()
        tenant_id = uuid.uuid4()
        
        usage = tracker.get_usage(tenant_id)
        assert usage["prompt_tokens"] == 0
        assert usage["completion_tokens"] == 0
        assert usage["total_tokens"] == 0
        assert usage["request_count"] == 0


class TestCreateChatCompletion:
    """Test non-streaming chat completion"""

    async def test_create_chat_completion_success(
        self, mock_openai_client, sample_messages, test_tenant_id
    ):
        """Test successful chat completion"""
        # Mock OpenAI response
        mock_response = MagicMock()
        mock_response.choices = [
            MagicMock(
                message=MagicMock(content="I don't have real-time weather data."),
                finish_reason="stop",
            )
        ]
        mock_response.usage = MagicMock(
            prompt_tokens=50,
            completion_tokens=25,
            total_tokens=75,
        )
        mock_response.model = "gpt-4-turbo-preview"
        
        mock_openai_client.client.chat.completions.create = AsyncMock(
            return_value=mock_response
        )
        
        content, metadata = await mock_openai_client.create_chat_completion(
            messages=sample_messages,
            tenant_id=test_tenant_id,
        )
        
        assert content == "I don't have real-time weather data."
        assert metadata["model"] == "gpt-4-turbo-preview"
        assert metadata["finish_reason"] == "stop"
        assert metadata["prompt_tokens"] == 50
        assert metadata["completion_tokens"] == 25
        assert metadata["total_tokens"] == 75

    async def test_create_chat_completion_with_overrides(
        self, mock_openai_client, sample_messages, test_tenant_id
    ):
        """Test chat completion with parameter overrides"""
        mock_response = MagicMock()
        mock_response.choices = [
            MagicMock(message=MagicMock(content="Response"), finish_reason="stop")
        ]
        mock_response.usage = MagicMock(prompt_tokens=10, completion_tokens=5, total_tokens=15)
        mock_response.model = "gpt-3.5-turbo"
        
        mock_openai_client.client.chat.completions.create = AsyncMock(
            return_value=mock_response
        )
        
        content, metadata = await mock_openai_client.create_chat_completion(
            messages=sample_messages,
            tenant_id=test_tenant_id,
            temperature=0.9,
            max_tokens=500,
            model="gpt-3.5-turbo",
        )
        
        # Verify correct parameters were passed
        call_kwargs = mock_openai_client.client.chat.completions.create.call_args.kwargs
        assert call_kwargs["temperature"] == 0.9
        assert call_kwargs["max_tokens"] == 500
        assert call_kwargs["model"] == "gpt-3.5-turbo"

    async def test_create_chat_completion_rate_limit_retry(
        self, mock_openai_client, sample_messages, test_tenant_id
    ):
        """Test retry on rate limit error"""
        # First call fails with rate limit, second succeeds
        mock_response = MagicMock()
        mock_response.choices = [
            MagicMock(message=MagicMock(content="Success"), finish_reason="stop")
        ]
        mock_response.usage = MagicMock(prompt_tokens=10, completion_tokens=5, total_tokens=15)
        mock_response.model = "gpt-4"
        
        mock_openai_client.client.chat.completions.create = AsyncMock(
            side_effect=[
                _make_rate_limit_error(),
                mock_response,
            ]
        )
        
        with patch("asyncio.sleep", new_callable=AsyncMock):
            content, metadata = await mock_openai_client.create_chat_completion(
                messages=sample_messages,
                tenant_id=test_tenant_id,
            )
        
        assert content == "Success"
        # Verify it was called twice (first failed, second succeeded)
        assert mock_openai_client.client.chat.completions.create.call_count == 2

    async def test_create_chat_completion_rate_limit_exhausted(
        self, mock_openai_client, sample_messages, test_tenant_id
    ):
        """Test failure after exhausting retries"""
        mock_openai_client.client.chat.completions.create = AsyncMock(
            side_effect=_make_rate_limit_error()
        )
        
        with patch("asyncio.sleep", new_callable=AsyncMock):
            with pytest.raises(OpenAIAPIError) as exc_info:
                await mock_openai_client.create_chat_completion(
                    messages=sample_messages,
                    tenant_id=test_tenant_id,
                )
        
        assert "Rate limit exceeded" in str(exc_info.value)
        # Should have tried MAX_RETRIES + 1 times (initial + retries)
        assert (
            mock_openai_client.client.chat.completions.create.call_count
            == mock_openai_client.MAX_RETRIES + 1
        )

    async def test_create_chat_completion_api_error_retriable(
        self, mock_openai_client, sample_messages, test_tenant_id
    ):
        """Test retry on retriable API error"""
        mock_response = MagicMock()
        mock_response.choices = [
            MagicMock(message=MagicMock(content="Success"), finish_reason="stop")
        ]
        mock_response.usage = MagicMock(prompt_tokens=10, completion_tokens=5, total_tokens=15)
        mock_response.model = "gpt-4"
        
        error = _make_api_error()
        
        mock_openai_client.client.chat.completions.create = AsyncMock(
            side_effect=[error, mock_response]
        )
        
        with patch("asyncio.sleep", new_callable=AsyncMock):
            content, metadata = await mock_openai_client.create_chat_completion(
                messages=sample_messages,
                tenant_id=test_tenant_id,
            )
        
        assert content == "Success"

    async def test_create_chat_completion_api_error_not_retriable(
        self, mock_openai_client, sample_messages, test_tenant_id
    ):
        """Test immediate failure on non-retriable API error"""
        error = _make_api_error("Bad request", status_code=400)
        
        mock_openai_client.client.chat.completions.create = AsyncMock(side_effect=error)
        
        with pytest.raises(OpenAIAPIError) as exc_info:
            await mock_openai_client.create_chat_completion(
                messages=sample_messages,
                tenant_id=test_tenant_id,
            )
        
        assert "OpenAI API error" in str(exc_info.value)
        # Should only try once (no retries for non-retriable errors)
        assert mock_openai_client.client.chat.completions.create.call_count == 1

    async def test_create_chat_completion_connection_error(
        self, mock_openai_client, sample_messages, test_tenant_id
    ):
        """Test retry on connection error"""
        mock_response = MagicMock()
        mock_response.choices = [
            MagicMock(message=MagicMock(content="Success"), finish_reason="stop")
        ]
        mock_response.usage = MagicMock(prompt_tokens=10, completion_tokens=5, total_tokens=15)
        mock_response.model = "gpt-4"
        
        mock_openai_client.client.chat.completions.create = AsyncMock(
            side_effect=[
                _make_connection_error(),
                mock_response,
            ]
        )
        
        with patch("asyncio.sleep", new_callable=AsyncMock):
            content, metadata = await mock_openai_client.create_chat_completion(
                messages=sample_messages,
                tenant_id=test_tenant_id,
            )
        
        assert content == "Success"

    async def test_create_chat_completion_unexpected_error(
        self, mock_openai_client, sample_messages, test_tenant_id
    ):
        """Test handling of unexpected errors"""
        mock_openai_client.client.chat.completions.create = AsyncMock(
            side_effect=Exception("Unexpected error")
        )
        
        with pytest.raises(OpenAIClientError) as exc_info:
            await mock_openai_client.create_chat_completion(
                messages=sample_messages,
                tenant_id=test_tenant_id,
            )
        
        assert "Failed to create chat completion" in str(exc_info.value)


class TestCreateChatCompletionStream:
    """Test streaming chat completion"""

    async def test_create_chat_completion_stream_success(
        self, mock_openai_client, sample_messages, test_tenant_id
    ):
        """Test successful streaming chat completion"""
        # Mock streaming response chunks
        chunks = [
            MagicMock(
                choices=[
                    MagicMock(delta=MagicMock(content="Hello"), finish_reason=None)
                ]
            ),
            MagicMock(
                choices=[
                    MagicMock(delta=MagicMock(content=" there"), finish_reason=None)
                ]
            ),
            MagicMock(
                choices=[
                    MagicMock(delta=MagicMock(content="!"), finish_reason="stop")
                ]
            ),
        ]
        
        async def mock_stream():
            for chunk in chunks:
                yield chunk
        
        mock_openai_client.client.chat.completions.create = AsyncMock(
            return_value=mock_stream()
        )
        
        result_chunks = []
        async for chunk in mock_openai_client.create_chat_completion_stream(
            messages=sample_messages,
            tenant_id=test_tenant_id,
        ):
            result_chunks.append(chunk)
        
        assert result_chunks == ["Hello", " there", "!"]

    async def test_create_chat_completion_stream_with_overrides(
        self, mock_openai_client, sample_messages, test_tenant_id
    ):
        """Test streaming with parameter overrides"""
        async def mock_stream():
            yield MagicMock(
                choices=[
                    MagicMock(delta=MagicMock(content="Test"), finish_reason="stop")
                ]
            )
        
        mock_openai_client.client.chat.completions.create = AsyncMock(
            return_value=mock_stream()
        )
        
        result = []
        async for chunk in mock_openai_client.create_chat_completion_stream(
            messages=sample_messages,
            tenant_id=test_tenant_id,
            temperature=0.5,
            max_tokens=200,
            model="gpt-3.5-turbo",
        ):
            result.append(chunk)
        
        # Verify correct parameters were passed
        call_kwargs = mock_openai_client.client.chat.completions.create.call_args.kwargs
        assert call_kwargs["temperature"] == 0.5
        assert call_kwargs["max_tokens"] == 200
        assert call_kwargs["model"] == "gpt-3.5-turbo"
        assert call_kwargs["stream"] is True

    async def test_create_chat_completion_stream_rate_limit_error(
        self, mock_openai_client, sample_messages, test_tenant_id
    ):
        """Test streaming rate limit error"""
        mock_openai_client.client.chat.completions.create = AsyncMock(
            side_effect=_make_rate_limit_error()
        )
        
        with pytest.raises(OpenAIAPIError) as exc_info:
            async for _ in mock_openai_client.create_chat_completion_stream(
                messages=sample_messages,
                tenant_id=test_tenant_id,
            ):
                pass
        
        assert "Rate limit exceeded" in str(exc_info.value)

    async def test_create_chat_completion_stream_api_error(
        self, mock_openai_client, sample_messages, test_tenant_id
    ):
        """Test streaming API error"""
        mock_openai_client.client.chat.completions.create = AsyncMock(
            side_effect=_make_api_error()
        )
        
        with pytest.raises(OpenAIAPIError):
            async for _ in mock_openai_client.create_chat_completion_stream(
                messages=sample_messages,
                tenant_id=test_tenant_id,
            ):
                pass

    async def test_create_chat_completion_stream_connection_error(
        self, mock_openai_client, sample_messages, test_tenant_id
    ):
        """Test streaming connection error"""
        mock_openai_client.client.chat.completions.create = AsyncMock(
            side_effect=_make_connection_error()
        )
        
        with pytest.raises(OpenAIAPIError):
            async for _ in mock_openai_client.create_chat_completion_stream(
                messages=sample_messages,
                tenant_id=test_tenant_id,
            ):
                pass


class TestConvenienceMethods:
    """Test convenience methods"""

    async def test_create_chat_completion_with_system_prompt(
        self, mock_openai_client, test_tenant_id
    ):
        """Test convenience method with system prompt"""
        mock_response = MagicMock()
        mock_response.choices = [
            MagicMock(message=MagicMock(content="Response"), finish_reason="stop")
        ]
        mock_response.usage = MagicMock(prompt_tokens=10, completion_tokens=5, total_tokens=15)
        mock_response.model = "gpt-4"
        
        mock_openai_client.client.chat.completions.create = AsyncMock(
            return_value=mock_response
        )
        
        content, metadata = await mock_openai_client.create_chat_completion_with_system_prompt(
            system_prompt="You are helpful.",
            user_message="Hello!",
            tenant_id=test_tenant_id,
        )
        
        assert content == "Response"
        
        # Verify messages were constructed correctly
        call_kwargs = mock_openai_client.client.chat.completions.create.call_args.kwargs
        messages = call_kwargs["messages"]
        assert len(messages) == 2
        assert messages[0]["role"] == "system"
        assert messages[0]["content"] == "You are helpful."
        assert messages[1]["role"] == "user"
        assert messages[1]["content"] == "Hello!"

    async def test_create_chat_completion_with_system_prompt_and_history(
        self, mock_openai_client, test_tenant_id
    ):
        """Test convenience method with conversation history"""
        mock_response = MagicMock()
        mock_response.choices = [
            MagicMock(message=MagicMock(content="Response"), finish_reason="stop")
        ]
        mock_response.usage = MagicMock(prompt_tokens=10, completion_tokens=5, total_tokens=15)
        mock_response.model = "gpt-4"
        
        mock_openai_client.client.chat.completions.create = AsyncMock(
            return_value=mock_response
        )
        
        history = [
            HumanMessage(content="Previous question"),
            AIMessage(content="Previous answer"),
        ]
        
        content, metadata = await mock_openai_client.create_chat_completion_with_system_prompt(
            system_prompt="You are helpful.",
            user_message="New question",
            tenant_id=test_tenant_id,
            conversation_history=history,
        )
        
        # Verify messages include history
        call_kwargs = mock_openai_client.client.chat.completions.create.call_args.kwargs
        messages = call_kwargs["messages"]
        assert len(messages) == 4
        assert messages[0]["role"] == "system"
        assert messages[1]["role"] == "user"
        assert messages[1]["content"] == "Previous question"
        assert messages[2]["role"] == "assistant"
        assert messages[2]["content"] == "Previous answer"
        assert messages[3]["role"] == "user"
        assert messages[3]["content"] == "New question"

    def test_get_token_usage(self, mock_openai_client, test_tenant_id):
        """Test getting token usage for tenant"""
        # Track some usage
        token_tracker.track_usage(
            tenant_id=test_tenant_id,
            model="gpt-4",
            prompt_tokens=100,
            completion_tokens=50,
            total_tokens=150,
        )
        
        usage = mock_openai_client.get_token_usage(test_tenant_id)
        
        assert usage["total_tokens"] >= 150  # May have usage from other tests
        assert usage["request_count"] >= 1


class TestFactoryFunction:
    """Test factory function"""

    def test_get_openai_client_defaults(self):
        """Test factory function with defaults"""
        with patch("app.services.openai_client.settings") as mock_settings:
            mock_settings.OPENAI_API_KEY = "test_key"
            mock_settings.OPENAI_MODEL = "gpt-4"
            mock_settings.AI_TEMPERATURE = 0.7
            mock_settings.AI_MAX_TOKENS = 1000
            
            client = get_openai_client()
            
            assert client.api_key == "test_key"
            assert client.model == "gpt-4"
            assert client.temperature == 0.7
            assert client.max_tokens == 1000

    def test_get_openai_client_custom(self):
        """Test factory function with custom parameters"""
        client = get_openai_client(
            api_key="custom_key",
            model="gpt-3.5-turbo",
            temperature=0.5,
            max_tokens=500,
        )
        
        assert client.api_key == "custom_key"
        assert client.model == "gpt-3.5-turbo"
        assert client.temperature == 0.5
        assert client.max_tokens == 500
