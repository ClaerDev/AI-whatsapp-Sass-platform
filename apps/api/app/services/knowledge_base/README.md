# Knowledge Base Services

This directory contains services for managing business knowledge bases, including document processing, embedding generation, and retrieval.

## Document Processor

The `DocumentProcessor` service handles document upload, parsing, and chunking for the knowledge base system.

### Features

- **File Type Support**: Text files (.txt) and PDF files (.pdf)
- **Configurable Chunking**: Split documents into overlapping chunks for better context preservation
- **Multi-Tenancy**: All documents are scoped to a specific tenant (business)
- **Metadata Storage**: Track document details including file size, type, and processing status

### Usage Example

```python
from app.services.knowledge_base import DocumentProcessor
from sqlalchemy.ext.asyncio import AsyncSession
import uuid

# Initialize processor with custom chunk settings
processor = DocumentProcessor(
    chunk_size=1000,      # Characters per chunk
    chunk_overlap=200     # Overlapping characters between chunks
)

# Process an uploaded document
async def handle_document_upload(
    db: AsyncSession,
    tenant_id: uuid.UUID,
    file: BinaryIO,
    filename: str
):
    # Create document record
    document = await processor.process_document(
        db=db,
        tenant_id=tenant_id,
        file=file,
        filename=filename,
        title="My Business FAQ"
    )
    
    # Chunk the document for embedding
    chunks = await processor.chunk_document(document)
    
    # Each chunk contains:
    # - text: The chunk content
    # - index: Position in document
    # - metadata: Document info and chunk positions
    
    return document, chunks
```

### Configuration

#### Chunk Size
Default: 1000 characters

Determines how large each text chunk should be. Larger chunks provide more context but may exceed embedding model limits.

#### Chunk Overlap
Default: 200 characters

The number of characters that overlap between consecutive chunks. Overlap helps preserve context at chunk boundaries.

### File Type Support

#### Text Files (.txt)
- Supports UTF-8 encoding (primary)
- Fallback to Latin-1 encoding
- No size limit beyond MAX_FILE_SIZE

#### PDF Files (.pdf)
- Requires `pypdf` library
- Extracts text from all pages
- Handles multi-page documents
- Skips pages that fail to extract

### Error Handling

The service raises specific exceptions for different error conditions:

- `UnsupportedFileTypeError`: File type not supported
- `DocumentTooLargeError`: File exceeds MAX_FILE_SIZE (10 MB)
- `DocumentParsingError`: Failed to parse document content

```python
from app.services.knowledge_base import (
    DocumentProcessor,
    UnsupportedFileTypeError,
    DocumentTooLargeError,
    DocumentParsingError
)

try:
    document = await processor.process_document(...)
except UnsupportedFileTypeError as e:
    # Handle unsupported file type
    return {"error": "File type not supported"}
except DocumentTooLargeError as e:
    # Handle file too large
    return {"error": "File is too large"}
except DocumentParsingError as e:
    # Handle parsing error
    return {"error": "Failed to parse document"}
```

### Database Schema

Documents are stored in the `knowledge_documents` table:

```sql
knowledge_documents
├── id (UUID, PK)
├── tenant_id (UUID, FK to businesses)
├── title (VARCHAR)
├── content (TEXT)
├── file_type (VARCHAR)
├── file_size (INTEGER)
├── chunk_count (INTEGER)
├── processing_status (VARCHAR)
├── created_at (TIMESTAMP)
└── updated_at (TIMESTAMP)
```

### Processing Status

Documents have the following status values:

- `pending`: Document created, awaiting embedding generation
- `processing`: Embeddings being generated
- `completed`: All embeddings generated successfully
- `failed`: Embedding generation failed

### Multi-Tenancy

All document operations are tenant-scoped:

1. Documents are created with a `tenant_id`
2. Chunks inherit the `tenant_id` from their parent document
3. Vector embeddings are filtered by `tenant_id` during retrieval

This ensures complete data isolation between businesses.

## Next Steps

After processing documents:

1. Generate embeddings using the `Embedder` service
2. Store embeddings in `vector_embeddings` table
3. Use `Retriever` service for similarity search during RAG queries

