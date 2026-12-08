export interface IndexedDocument { id: string; filename: string; mime_type: string; chunk_count: number; created_at: string; }
export interface RetrievedSource { document_id: string; filename: string; chunk_index: number; content: string; score: number; metadata: { start_line?: number; end_line?: number; page?: number; source_type?: string; }; }
export interface WorkspaceFileEntry { path: string; is_dir: boolean; size: number; }
