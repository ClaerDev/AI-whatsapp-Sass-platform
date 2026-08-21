-- Initialize PostgreSQL with pgvector extension
CREATE EXTENSION IF NOT EXISTS vector;

-- Create a test to verify pgvector is working
SELECT vector_in('1,2,3');

-- Log successful initialization
DO $$
BEGIN
  RAISE NOTICE 'pgvector extension initialized successfully';
END $$;
