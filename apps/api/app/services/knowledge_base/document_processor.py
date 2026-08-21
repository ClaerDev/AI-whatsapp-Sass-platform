"""Document processor service - handles document upload, parsing, and chunking"""

import io
import logging
import uuid
from typing import BinaryIO

from sqlalchemy.ext.asyncio import AsyncSession

from app.models.knowledge_document import KnowledgeDocument

logger = logging.getLogger(__name__)


class DocumentProcessorError(Exception):
    """Base exception for document processing errors"""

    pass


class UnsupportedFileTypeError(DocumentProcessorError):
    """Raised when file type is not supported"""

    pass


class DocumentTooLargeError(DocumentProcessorError):
    """Raised when document exceeds size limits"""

    pass


class DocumentParsingError(DocumentProcessorError):
    """Raised when document cannot be parsed"""

    pass


class DocumentProcessor:
    """
    Service for processing uploaded documents.
    
    Supports:
    - Text files (.txt)
    - PDF files (.pdf)
    - Text chunking with configurable size and overlap
    - Document metadata storage
    """

    # File type configurations
    SUPPORTED_FILE_TYPES = {".txt", ".pdf"}
    MAX_FILE_SIZE = 10 * 1024 * 1024  # 10 MB

    # Chunking configurations (can be overridden per instance)
    DEFAULT_CHUNK_SIZE = 1000  # characters
    DEFAULT_CHUNK_OVERLAP = 200  # characters

    def __init__(
        self,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        chunk_overlap: int = DEFAULT_CHUNK_OVERLAP,
    ):
        """
        Initialize document processor.
        
        Args:
            chunk_size: Number of characters per chunk
            chunk_overlap: Number of overlapping characters between chunks
        """
        if chunk_overlap >= chunk_size:
            raise ValueError("chunk_overlap must be less than chunk_size")

        self.chunk_size = chunk_size
        self.chunk_overlap = chunk_overlap

    async def process_document(
        self,
        db: AsyncSession,
        tenant_id: uuid.UUID,
        file: BinaryIO,
        filename: str,
        title: str | None = None,
    ) -> KnowledgeDocument:
        """
        Process an uploaded document.
        
        Args:
            db: Database session
            tenant_id: Business tenant ID
            file: File object to process
            filename: Original filename
            title: Optional custom title (defaults to filename)
            
        Returns:
            Created KnowledgeDocument with processing_status='pending'
            
        Raises:
            UnsupportedFileTypeError: If file type is not supported
            DocumentTooLargeError: If file exceeds size limit
            DocumentParsingError: If document cannot be parsed
        """
        # Validate file type
        file_type = self._extract_file_type(filename)
        if file_type not in self.SUPPORTED_FILE_TYPES:
            raise UnsupportedFileTypeError(
                f"File type '{file_type}' is not supported. "
                f"Supported types: {', '.join(self.SUPPORTED_FILE_TYPES)}"
            )

        # Read file content
        file_content = file.read()
        file_size = len(file_content)

        # Validate file size
        if file_size > self.MAX_FILE_SIZE:
            raise DocumentTooLargeError(
                f"File size {file_size} bytes exceeds maximum {self.MAX_FILE_SIZE} bytes"
            )

        # Parse document content
        try:
            content = await self._parse_document(file_content, file_type)
        except Exception as e:
            logger.error(f"Failed to parse document {filename}: {e}")
            raise DocumentParsingError(f"Failed to parse document: {e}")

        # Use filename as title if not provided
        document_title = title or filename

        # Create document record
        document = KnowledgeDocument(
            tenant_id=tenant_id,
            title=document_title,
            content=content,
            file_type=file_type,
            file_size=file_size,
            processing_status="pending",
            chunk_count=0,
        )

        db.add(document)
        await db.commit()
        await db.refresh(document)

        logger.info(
            f"Document created: id={document.id}, tenant_id={tenant_id}, "
            f"title={document_title}, size={file_size}"
        )

        return document

    async def chunk_document(self, document: KnowledgeDocument) -> list[dict]:
        """
        Split document content into overlapping chunks.
        
        Args:
            document: KnowledgeDocument to chunk
            
        Returns:
            List of chunk dictionaries with 'text', 'index', and 'metadata'
        """
        content = document.content
        chunks = []

        if not content.strip():
            logger.warning(f"Document {document.id} has empty content")
            return chunks

        # Calculate chunk positions
        start = 0
        chunk_index = 0

        while start < len(content):
            # Calculate end position for this chunk
            end = start + self.chunk_size

            # Extract chunk text
            chunk_text = content[start:end]

            # Skip empty chunks
            if chunk_text.strip():
                chunks.append(
                    {
                        "text": chunk_text,
                        "index": chunk_index,
                        "metadata": {
                            "document_id": str(document.id),
                            "document_title": document.title,
                            "chunk_size": len(chunk_text),
                            "start_position": start,
                            "end_position": end,
                        },
                    }
                )
                chunk_index += 1

            # Move to next chunk position with overlap
            start += self.chunk_size - self.chunk_overlap

        logger.info(f"Document {document.id} chunked into {len(chunks)} chunks")
        return chunks

    async def _parse_document(self, content: bytes, file_type: str) -> str:
        """
        Parse document content based on file type.
        
        Args:
            content: Raw file content as bytes
            file_type: File extension (e.g., '.txt', '.pdf')
            
        Returns:
            Parsed text content
            
        Raises:
            DocumentParsingError: If parsing fails
        """
        if file_type == ".txt":
            return await self._parse_text_file(content)
        elif file_type == ".pdf":
            return await self._parse_pdf_file(content)
        else:
            raise DocumentParsingError(f"No parser available for file type: {file_type}")

    async def _parse_text_file(self, content: bytes) -> str:
        """
        Parse text file content.
        
        Args:
            content: Raw file content as bytes
            
        Returns:
            Decoded text content
            
        Raises:
            DocumentParsingError: If decoding fails
        """
        try:
            # Try UTF-8 first
            return content.decode("utf-8")
        except UnicodeDecodeError:
            try:
                # Fallback to latin-1
                return content.decode("latin-1")
            except Exception as e:
                raise DocumentParsingError(f"Failed to decode text file: {e}")

    async def _parse_pdf_file(self, content: bytes) -> str:
        """
        Parse PDF file content.
        
        Args:
            content: Raw file content as bytes
            
        Returns:
            Extracted text content
            
        Raises:
            DocumentParsingError: If PDF parsing fails
        """
        try:
            import pypdf
        except ImportError:
            raise DocumentParsingError(
                "pypdf library is required for PDF parsing. Install with: pip install pypdf"
            )

        try:
            pdf_file = io.BytesIO(content)
            pdf_reader = pypdf.PdfReader(pdf_file)

            # Extract text from all pages
            text_parts = []
            for page_num, page in enumerate(pdf_reader.pages):
                try:
                    text = page.extract_text()
                    if text.strip():
                        text_parts.append(text)
                except Exception as e:
                    logger.warning(f"Failed to extract text from page {page_num}: {e}")
                    continue

            if not text_parts:
                raise DocumentParsingError("No text could be extracted from PDF")

            return "\n\n".join(text_parts)

        except Exception as e:
            raise DocumentParsingError(f"Failed to parse PDF: {e}")

    def _extract_file_type(self, filename: str) -> str:
        """
        Extract file extension from filename.
        
        Args:
            filename: Original filename
            
        Returns:
            Lowercase file extension including dot (e.g., '.txt')
        """
        if "." not in filename:
            return ""

        return "." + filename.rsplit(".", 1)[-1].lower()

