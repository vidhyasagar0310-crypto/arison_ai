CREATE EXTENSION IF NOT EXISTS vector;

CREATE UNIQUE INDEX IF NOT EXISTS uq_documents_project_filename
    ON documents (project_id, filename);

CREATE INDEX IF NOT EXISTS ix_document_chunks_embedding_hnsw
    ON document_chunks
    USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

CREATE INDEX IF NOT EXISTS ix_documents_project_id ON documents (project_id);
CREATE INDEX IF NOT EXISTS ix_document_chunks_document_id ON document_chunks (document_id);
