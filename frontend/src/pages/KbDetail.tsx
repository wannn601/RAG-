import { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { api } from '../api';
import UploadBox from '../components/UploadBox';
import type { ChunkItem, DocStatus, DocumentItem, KnowledgeBase } from '../types';

const STATUS_STYLE: Record<DocStatus, { label: string; className: string }> = {
  pending: { label: '排队中', className: 'bg-slate-100 text-slate-600' },
  parsing: { label: '解析中', className: 'bg-amber-50 text-amber-600' },
  indexing: { label: '入库中', className: 'bg-sky-50 text-sky-600' },
  ready: { label: '已完成', className: 'bg-emerald-50 text-emerald-600' },
  failed: { label: '失败', className: 'bg-red-50 text-red-600' },
};

const IN_PROGRESS: DocStatus[] = ['pending', 'parsing', 'indexing'];

function formatSize(bytes: number): string {
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

export default function KbDetail() {
  const { id } = useParams();
  const kbId = Number(id);
  const [kb, setKb] = useState<KnowledgeBase | null>(null);
  const [docs, setDocs] = useState<DocumentItem[]>([]);
  const [error, setError] = useState('');
  const [chunkDoc, setChunkDoc] = useState<DocumentItem | null>(null);
  const [chunks, setChunks] = useState<ChunkItem[]>([]);
  const [chunkLoading, setChunkLoading] = useState(false);

  const loadKb = useCallback(async () => {
    try {
      setKb(await api.getKb(kbId));
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载知识库失败');
    }
  }, [kbId]);

  const loadDocs = useCallback(async () => {
    try {
      setDocs(await api.listDocuments(kbId));
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载文档失败');
    }
  }, [kbId]);

  useEffect(() => {
    void loadKb();
    void loadDocs();
  }, [loadKb, loadDocs]);

  useEffect(() => {
    const hasProgress = docs.some((doc) => IN_PROGRESS.includes(doc.status));
    if (!hasProgress) return;
    const timer = window.setInterval(() => {
      void loadDocs();
      void loadKb();
    }, 2000);
    return () => window.clearInterval(timer);
  }, [docs, loadDocs, loadKb]);

  const upload = async (file: File) => {
    await api.uploadDocument(kbId, file);
    await loadDocs();
    await loadKb();
  };

  const remove = async (doc: DocumentItem) => {
    if (!window.confirm(`确认删除文档「${doc.filename}」？`)) return;
    try {
      await api.deleteDocument(doc.id);
      if (chunkDoc?.id === doc.id) {
        setChunkDoc(null);
        setChunks([]);
      }
      await loadDocs();
      await loadKb();
    } catch (err) {
      setError(err instanceof Error ? err.message : '删除失败');
    }
  };

  const openChunks = async (doc: DocumentItem) => {
    setChunkDoc(doc);
    setChunks([]);
    setChunkLoading(true);
    try {
      setChunks(await api.listChunks(doc.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载切片失败');
    } finally {
      setChunkLoading(false);
    }
  };

  return (
    <div>
      <div className="mb-5 flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 text-xs text-slate-400">
            <Link to="/kb" className="hover:text-slate-600">
              知识库
            </Link>
            <span>/</span>
            <span>{kb?.name ?? '加载中'}</span>
          </div>
          <h1 className="mt-1 text-base font-semibold text-slate-900">{kb?.name ?? '加载中…'}</h1>
          <p className="mt-0.5 text-xs text-slate-500">
            {kb?.description || '暂无描述'}
            {kb ? ` · ${kb.document_count} 篇文档 · ${kb.chunk_count} 个切片` : ''}
          </p>
        </div>
        <div className="flex gap-2">
          <Link to={`/chat/${kbId}`} className="btn-primary">
            开始问答
          </Link>
          <Link to={`/eval/${kbId}`} className="btn-ghost">
            评测
          </Link>
        </div>
      </div>

      {error ? <p className="mb-4 text-xs text-red-600">{error}</p> : null}

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_360px]">
        <div className="card overflow-hidden">
          <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
            <h2 className="text-sm font-medium text-slate-800">文档列表</h2>
            <span className="text-xs text-slate-400">{docs.length} 篇</span>
          </div>
          {docs.length === 0 ? (
            <p className="px-4 py-12 text-center text-sm text-slate-400">
              还没有文档，先在右侧上传
            </p>
          ) : (
            <table className="w-full text-sm">
              <thead className="bg-slate-50 text-xs text-slate-500">
                <tr>
                  <th className="px-4 py-2 text-left font-medium">文件名</th>
                  <th className="px-3 py-2 text-left font-medium">大小</th>
                  <th className="px-3 py-2 text-left font-medium">页数</th>
                  <th className="px-3 py-2 text-left font-medium">状态</th>
                  <th className="px-4 py-2 text-right font-medium">操作</th>
                </tr>
              </thead>
              <tbody>
                {docs.map((doc) => {
                  const status = STATUS_STYLE[doc.status];
                  return (
                    <tr key={doc.id} className="border-t border-slate-100">
                      <td className="max-w-[240px] truncate px-4 py-3" title={doc.filename}>
                        {doc.filename}
                      </td>
                      <td className="px-3 py-3 text-xs text-slate-500">{formatSize(doc.file_size)}</td>
                      <td className="px-3 py-3 text-xs text-slate-500">{doc.page_count ?? '-'}</td>
                      <td className="px-3 py-3">
                        <span className={`badge ${status.className}`}>{status.label}</span>
                        {doc.status === 'failed' && doc.error_message ? (
                          <p className="mt-1 max-w-[220px] truncate text-[11px] text-red-500" title={doc.error_message}>
                            {doc.error_message}
                          </p>
                        ) : null}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="inline-flex gap-1">
                          <button
                            type="button"
                            className="btn-ghost px-2 py-1 text-xs"
                            onClick={() => void openChunks(doc)}
                          >
                            切片
                          </button>
                          <button
                            type="button"
                            className="btn-danger px-2 py-1 text-xs"
                            onClick={() => void remove(doc)}
                          >
                            删除
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          )}
        </div>

        <div className="space-y-4">
          <div className="card p-4">
            <h2 className="mb-3 text-sm font-medium text-slate-800">上传文档</h2>
            <UploadBox onUpload={upload} />
          </div>

          {chunkDoc ? (
            <div className="card flex max-h-[520px] flex-col p-4">
              <div className="mb-2 flex items-center justify-between">
                <div className="min-w-0">
                  <h2 className="truncate text-sm font-medium text-slate-800">{chunkDoc.filename}</h2>
                  <p className="text-xs text-slate-400">{chunks.length} 个切片</p>
                </div>
                <button
                  type="button"
                  className="btn-ghost px-2 py-1 text-xs"
                  onClick={() => setChunkDoc(null)}
                >
                  收起
                </button>
              </div>
              <div className="flex-1 space-y-2 overflow-y-auto">
                {chunkLoading ? (
                  <p className="py-6 text-center text-xs text-slate-400">加载中…</p>
                ) : chunks.length === 0 ? (
                  <p className="py-6 text-center text-xs text-slate-400">暂无切片</p>
                ) : (
                  chunks.map((chunk) => (
                    <div key={chunk.id} className="rounded-lg border border-slate-200 p-3">
                      <div className="mb-1 flex gap-2 text-[11px] text-slate-400">
                        <span>#{chunk.chunk_index}</span>
                        {chunk.page_no ? <span>第 {chunk.page_no} 页</span> : null}
                        <span>{chunk.char_count} 字</span>
                      </div>
                      <p className="whitespace-pre-wrap text-xs leading-6 text-slate-600">
                        {chunk.content}
                      </p>
                    </div>
                  ))
                )}
              </div>
            </div>
          ) : null}
        </div>
      </div>
    </div>
  );
}
