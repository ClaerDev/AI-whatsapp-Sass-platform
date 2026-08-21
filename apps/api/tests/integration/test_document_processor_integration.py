"""Integration tests for document processor service with database"""

import io
import uuid

import pytest
from sqlalchemy import select

from app.models.knowledge_document import KnowledgeDocument
from app.services.knowledge_base import (
    DocumentParsingError,
    DocumentProcessor,
    DocumentTooLargeError,
    UnsupportedFileTypeError,
)


class TestDocumentProcessorIntegration:
    """Integration tests for DocumentProcessor with real database"""

    @pytest.mark.asyncio
    async def test_process_text_document_creates_database_record(self, db):
        """Test that processing a text document creates a database record"""
        processor = DocumentProcessor()
        tenant_id = uuid.uuid4()

        content = "This is a test document with some sample content."
        file = io.BytesIO(content.encode("utf-8"))
        filename = "test_document.txt"
        title = "Test Document"

        # Process document
        document = await processor.process_document(
            db=db, tenant_id=tenant_id, file=file, filename=filename, title=title
        )

        # Verify document was created
        assert document.id is not None
        assert document.tenant_id == tenant_id
        assert document.title == title
        assert document.content == content
        assert document.file_type == ".txt"
        assert document.file_size == len(content)
        assert document.processing_status == "pending"
        assert document.chunk_count == 0

        # Verify document exists in database
        result = await db.execute(
            select(KnowledgeDocument).where(KnowledgeDocument.id == document.id)
        )
        db_document = result.scalar_one_or_none()
        assert db_document is not None
        assert db_document.title == title

    @pytest.mark.asyncio
    async def test_process_document_with_unicode_content(self, db):
        """Test processing document with unicode characters"""
        processor = DocumentProcessor()
        tenant_id = uuid.uuid4()

        content = "Hello 你好 مرحبا Здравствуйте 🌟"
        file = io.BytesIO(content.encode("utf-8"))
        filename = "unicode.txt"

        document = await processor.process_document(
            db=db, tenant_id=tenant_id, file=file, filename=filename
        )

        assert document.content == content

    @pytest.mark.asyncio
    async def test_process_multiple_documents_for_same_tenant(self, db):
        """Test processing multiple documents for the same tenant"""
        processor = DocumentProcessor()
        tenant_id = uuid.uuid4()

        # Create first document
        file1 = io.BytesIO(b"First document content")
        doc1 = await processor.process_document(
            db=db, tenant_id=tenant_id, file=file1, filename="doc1.txt", title="Document 1"
        )

        # Create second document
        file2 = io.BytesIO(b"Second document content")
        doc2 = await processor.process_document(
            db=db, tenant_id=tenant_id, file=file2, filename="doc2.txt", title="Document 2"
        )

        # Verify both documents exist for the tenant
        result = await db.execute(
            select(KnowledgeDocument).where(KnowledgeDocument.tenant_id == tenant_id)
        )
        documents = result.scalars().all()

        assert len(documents) == 2
        assert {doc.title for doc in documents} == {"Document 1", "Document 2"}

    @pytest.mark.asyncio
    async def test_process_documents_for_different_tenants(self, db):
        """Test data isolation - documents for different tenants"""
        processor = DocumentProcessor()
        tenant1_id = uuid.uuid4()
        tenant2_id = uuid.uuid4()

        # Create document for tenant 1
        file1 = io.BytesIO(b"Tenant 1 document")
        doc1 = await processor.process_document(
            db=db, tenant_id=tenant1_id, file=file1, filename="t1.txt"
        )

        # Create document for tenant 2
        file2 = io.BytesIO(b"Tenant 2 document")
        doc2 = await processor.process_document(
            db=db, tenant_id=tenant2_id, file=file2, filename="t2.txt"
        )

        # Verify tenant 1 can only see their document
        result1 = await db.execute(
            select(KnowledgeDocument).where(KnowledgeDocument.tenant_id == tenant1_id)
        )
        tenant1_docs = result1.scalars().all()
        assert len(tenant1_docs) == 1
        assert tenant1_docs[0].id == doc1.id

        # Verify tenant 2 can only see their document
        result2 = await db.execute(
            select(KnowledgeDocument).where(KnowledgeDocument.tenant_id == tenant2_id)
        )
        tenant2_docs = result2.scalars().all()
        assert len(tenant2_docs) == 1
        assert tenant2_docs[0].id == doc2.id

    @pytest.mark.asyncio
    async def test_chunk_document_persisted_in_database(self, db):
        """Test that chunking information is correctly associated with document"""
        processor = DocumentProcessor(chunk_size=100, chunk_overlap=20)
        tenant_id = uuid.uuid4()

        # Create document with content that will be chunked
        content = "a" * 250
        file = io.BytesIO(content.encode("utf-8"))

        document = await processor.process_document(
            db=db, tenant_id=tenant_id, file=file, filename="test.txt"
        )

        # Chunk the document
        chunks = await processor.chunk_document(document)

        # Verify chunks were created
        assert len(chunks) > 1
        assert all(chunk["metadata"]["document_id"] == str(document.id) for chunk in chunks)

    @pytest.mark.asyncio
    async def test_unsupported_file_type_does_not_create_record(self, db):
        """Test that unsupported file types don't create database records"""
        processor = DocumentProcessor()
        tenant_id = uuid.uuid4()

        file = io.BytesIO(b"content")
        filename = "document.docx"

        # Attempt to process unsupported file
        with pytest.raises(UnsupportedFileTypeError):
            await processor.process_document(db=db, tenant_id=tenant_id, file=file, filename=filename)

        # Verify no document was created
        result = await db.execute(
            select(KnowledgeDocument).where(KnowledgeDocument.tenant_id == tenant_id)
        )
        documents = result.scalars().all()
        assert len(documents) == 0

    @pytest.mark.asyncio
    async def test_file_too_large_does_not_create_record(self, db):
        """Test that files exceeding size limit don't create database records"""
        processor = DocumentProcessor()
        tenant_id = uuid.uuid4()

        # Create file larger than limit
        large_content = b"x" * (DocumentProcessor.MAX_FILE_SIZE + 1)
        file = io.BytesIO(large_content)
        filename = "large.txt"

        # Attempt to process large file
        with pytest.raises(DocumentTooLargeError):
            await processor.process_document(db=db, tenant_id=tenant_id, file=file, filename=filename)

        # Verify no document was created
        result = await db.execute(
            select(KnowledgeDocument).where(KnowledgeDocument.tenant_id == tenant_id)
        )
        documents = result.scalars().all()
        assert len(documents) == 0

    @pytest.mark.asyncio
    async def test_process_document_with_long_title(self, db):
        """Test processing document with long title (up to 255 chars)"""
        processor = DocumentProcessor()
        tenant_id = uuid.uuid4()

        file = io.BytesIO(b"content")
        long_title = "A" * 255  # Maximum length

        document = await processor.process_document(
            db=db, tenant_id=tenant_id, file=file, filename="test.txt", title=long_title
        )

        assert document.title == long_title
        assert len(document.title) == 255

    @pytest.mark.asyncio
    async def test_chunk_document_with_various_sizes(self, db):
        """Test chunking with different chunk sizes"""
        tenant_id = uuid.uuid4()

        # Test with small chunks
        processor_small = DocumentProcessor(chunk_size=50, chunk_overlap=10)
        content = "x" * 200
        file = io.BytesIO(content.encode("utf-8"))

        document = await processor_small.process_document(
            db=db, tenant_id=tenant_id, file=file, filename="test.txt"
        )

        chunks = await processor_small.chunk_document(document)

        # Verify chunking worked correctly
        assert len(chunks) == 5  # (200 - 50) / (50 - 10) + 1 = 5
        assert all(len(chunk["text"]) <= 50 for chunk in chunks)

    @pytest.mark.asyncio
    async def test_document_uses_filename_when_title_not_provided(self, db):
        """Test that filename is used as title when title is None"""
        processor = DocumentProcessor()
        tenant_id = uuid.uuid4()

        file = io.BytesIO(b"content")
        filename = "my_important_document.txt"

        document = await processor.process_document(
            db=db, tenant_id=tenant_id, file=file, filename=filename, title=None
        )

        assert document.title == filename

    @pytest.mark.asyncio
    async def test_process_empty_text_file(self, db):
        """Test processing an empty text file"""
        processor = DocumentProcessor()
        tenant_id = uuid.uuid4()

        file = io.BytesIO(b"")
        filename = "empty.txt"

        document = await processor.process_document(
            db=db, tenant_id=tenant_id, file=file, filename=filename
        )

        assert document.content == ""
        assert document.file_size == 0

        # Chunking empty document should return no chunks
        chunks = await processor.chunk_document(document)
        assert len(chunks) == 0

    @pytest.mark.asyncio
    async def test_chunk_metadata_accuracy(self, db):
        """Test that chunk metadata contains accurate information"""
        processor = DocumentProcessor(chunk_size=100, chunk_overlap=20)
        tenant_id = uuid.uuid4()

        content = "a" * 250
        file = io.BytesIO(content.encode("utf-8"))
        title = "Test Document"

        document = await processor.process_document(
            db=db, tenant_id=tenant_id, file=file, filename="test.txt", title=title
        )

        chunks = await processor.chunk_document(document)

        # Verify each chunk has correct metadata
        for chunk in chunks:
            metadata = chunk["metadata"]

            assert metadata["document_id"] == str(document.id)
            assert metadata["document_title"] == title
            assert "chunk_size" in metadata
            assert "start_position" in metadata
            assert "end_position" in metadata
            assert metadata["chunk_size"] == len(chunk["text"])


class TestDocumentProcessorErrorHandling:
    """Test error handling in DocumentProcessor"""

    @pytest.mark.asyncio
    async def test_invalid_utf8_text_file_uses_fallback(self, db):
        """Test that invalid UTF-8 files fallback to latin-1"""
        processor = DocumentProcessor()
        tenant_id = uuid.uuid4()

        # Create latin-1 encoded content
        content = "Café résumé".encode("latin-1")
        file = io.BytesIO(content)
        filename = "latin1.txt"

        document = await processor.process_document(
            db=db, tenant_id=tenant_id, file=file, filename=filename
        )

        # Should successfully parse with fallback encoding
        assert document.content is not None
        assert "Caf" in document.content  # Basic verification

