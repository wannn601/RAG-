export interface User {
  id: number;
  email: string;
  created_at: string;
}

export interface KnowledgeBase {
  id: number;
  name: string;
  description: string | null;
  chunk_strategy: ChunkStrategy;
  created_at: string;
  document_count: number;
  chunk_count: number;
}

export type ChunkStrategy = 'fixed' | 'paragraph' | 'recursive';

export type DocStatus = 'pending' | 'parsing' | 'indexing' | 'ready' | 'failed';

export interface DocumentItem {
  id: number;
  kb_id: number;
  filename: string;
  file_type: string;
  file_size: number;
  page_count: number | null;
  status: DocStatus;
  error_message: string | null;
  created_at: string;
}

export interface ChunkItem {
  id: number;
  chunk_index: number;
  page_no: number | null;
  content: string;
  char_count: number;
}

export interface Citation {
  index: number;
  chunk_id: number;
  document_id: number;
  filename: string;
  page_no: number | null;
  content: string;
}

export interface ChatSession {
  id: number;
  kb_id: number;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface ChatMessage {
  id: number | string;
  role: 'user' | 'assistant';
  content: string;
  citations: Citation[];
  prompt_tokens?: number;
  completion_tokens?: number;
  latency_ms?: number;
  created_at?: string;
  pending?: boolean;
  error?: string;
}

export interface EvalCase {
  id: number;
  question: string;
  expected_answer: string;
  expected_doc: string | null;
  expected_page: number | null;
  expected_keywords: string | null;
}

export interface EvalConfig {
  strategy: ChunkStrategy;
  rerank: boolean;
}

export interface EvalMetrics {
  [key: string]: number;
}

export interface EvalConfigSummary extends EvalConfig {
  metrics: EvalMetrics;
}

export interface EvalRun {
  id: number;
  kb_id: number;
  status: 'running' | 'done' | 'failed';
  config: { configs?: EvalConfig[] } | EvalConfig[];
  metrics: {
    configs?: EvalConfigSummary[];
    progress?: { current: number; total: number };
    case_count?: number;
    error?: string;
  };
  created_at: string;
}

export interface EvalResultItem {
  id: number;
  case_id: number;
  question: string;
  expected_answer: string;
  expected_doc: string | null;
  expected_page: number | null;
  predicted_answer: string | null;
  retrieved_chunk_ids: number[];
  metrics: Record<string, unknown>;
  latency_ms: number;
}

export interface EvalRunDetail extends EvalRun {
  results: EvalResultItem[];
}
