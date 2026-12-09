import { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { api } from '../api';
import type { EvalCase, EvalConfig, EvalRunDetail, EvalRun } from '../types';

const METRIC_COLUMNS: Array<{ key: string; label: string; percent?: boolean }> = [
  { key: 'retrieval_hit_rate', label: '检索命中率', percent: true },
  { key: 'keyword_recall', label: '关键词召回', percent: true },
  { key: 'citation_hit_rate', label: '引用命中率', percent: true },
  { key: 'answer_accuracy', label: '回答准确率', percent: true },
  { key: 'p50_latency_ms', label: 'P50(ms)' },
  { key: 'p95_latency_ms', label: 'P95(ms)' },
  { key: 'avg_tokens', label: '平均 Token' },
];

const STRATEGY_LABEL: Record<string, string> = {
  fixed: '固定长度',
  paragraph: '按段落',
  recursive: '递归切分',
};

const DEFAULT_CONFIGS: EvalConfig[] = [
  { strategy: 'fixed', rerank: false },
  { strategy: 'fixed', rerank: true },
  { strategy: 'paragraph', rerank: false },
  { strategy: 'paragraph', rerank: true },
  { strategy: 'recursive', rerank: false },
  { strategy: 'recursive', rerank: true },
];

export default function EvalPage() {
  const { kbId } = useParams();
  const kb = Number(kbId);

  const [cases, setCases] = useState<EvalCase[]>([]);
  const [selected, setSelected] = useState<EvalConfig[]>(DEFAULT_CONFIGS);
  const [run, setRun] = useState<EvalRunDetail | null>(null);
  const [history, setHistory] = useState<EvalRun[]>([]);
  const [message, setMessage] = useState('');
  const [error, setError] = useState('');
  const [starting, setStarting] = useState(false);
  const [sortKey, setSortKey] = useState<string | null>(null);
  const [ascending, setAscending] = useState(false);

  const loadCases = useCallback(async () => {
    try {
      setCases(await api.listEvalCases(kb));
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载测试集失败');
    }
  }, [kb]);

  const loadHistory = useCallback(async () => {
    try {
      setHistory(await api.listEvalRuns(kb));
    } catch {
      /* 历史记录失败不阻断主流程 */
    }
  }, [kb]);

  useEffect(() => {
    void loadCases();
    void loadHistory();
  }, [loadCases, loadHistory]);

  const importCsv = async (file: File | undefined) => {
    if (!file) return;
    setError('');
    try {
      const result = await api.importEvalCases(kb, file);
      setMessage(`导入成功 ${result.imported} 条，跳过 ${result.skipped} 条`);
      await loadCases();
    } catch (err) {
      setError(err instanceof Error ? err.message : '导入失败');
    }
  };

  const toggleConfig = (config: EvalConfig) => {
    const exists = selected.some(
      (item) => item.strategy === config.strategy && item.rerank === config.rerank,
    );
    setSelected(
      exists
        ? selected.filter(
            (item) => !(item.strategy === config.strategy && item.rerank === config.rerank),
          )
        : [...selected, config],
    );
  };

  const start = async () => {
    if (selected.length === 0) {
      setError('请至少选择一组配置');
      return;
    }
    setError('');
    setMessage('');
    setStarting(true);
    try {
      const created = await api.startEval(kb, selected);
      setRun({ ...created, results: [] });
      await loadHistory();
    } catch (err) {
      setError(err instanceof Error ? err.message : '启动评测失败');
    } finally {
      setStarting(false);
    }
  };

  const openRun = async (runId: number) => {
    try {
      setRun(await api.getEvalRun(runId));
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载评测结果失败');
    }
  };

  useEffect(() => {
    if (!run || run.status !== 'running') return;
    const timer = window.setInterval(async () => {
      try {
        const detail = await api.getEvalRun(run.id);
        setRun(detail);
        if (detail.status !== 'running') {
          await loadHistory();
        }
      } catch {
        /* 轮询失败下次再试 */
      }
    }, 2000);
    return () => window.clearInterval(timer);
  }, [run, loadHistory]);

  const exportReport = async () => {
    if (!run) return;
    try {
      const content = await api.exportEvalRun(run.id);
      const blob = new Blob([content], { type: 'text/markdown;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = `eval-run-${run.id}.md`;
      link.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err instanceof Error ? err.message : '导出失败');
    }
  };

  const progress = run?.metrics.progress;
  const summaries = [...(run?.metrics.configs ?? [])].sort((a, b) => {
    if (!sortKey) return 0;
    const left = Number(a.metrics?.[sortKey] ?? 0);
    const right = Number(b.metrics?.[sortKey] ?? 0);
    return ascending ? left - right : right - left;
  });

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 text-xs text-slate-400">
            <Link to="/kb" className="hover:text-slate-600">
              知识库
            </Link>
            <span>/</span>
            <Link to={`/kb/${kb}`} className="hover:text-slate-600">
              详情
            </Link>
            <span>/</span>
            <span>评测</span>
          </div>
          <h1 className="mt-1 text-base font-semibold text-slate-900">检索配置评测</h1>
          <p className="mt-0.5 text-xs text-slate-500">
            对比 3 种切分策略 × Rerank 开关共 6 组配置的检索与回答质量
          </p>
        </div>
        <div className="flex gap-2">
          <label className="btn-ghost cursor-pointer">
            导入 CSV 测试集
            <input
              type="file"
              accept=".csv"
              className="hidden"
              onChange={(event) => void importCsv(event.target.files?.[0])}
            />
          </label>
          <button type="button" className="btn-primary" disabled={starting} onClick={() => void start()}>
            {starting ? '提交中…' : '开始评测'}
          </button>
        </div>
      </div>

      {error ? <p className="text-xs text-red-600">{error}</p> : null}
      {message ? <p className="text-xs text-emerald-600">{message}</p> : null}

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <div className="space-y-4">
          <div className="card p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-medium text-slate-800">评测结果</h2>
              {run ? (
                <div className="flex items-center gap-2 text-xs text-slate-400">
                  <span>
                    第 {run.id} 次 · {run.status === 'running' ? '进行中' : run.status === 'done' ? '已完成' : '失败'}
                  </span>
                  {run.status === 'done' ? (
                    <button type="button" className="btn-ghost px-2 py-1 text-xs" onClick={() => void exportReport()}>
                      导出 Markdown
                    </button>
                  ) : null}
                </div>
              ) : null}
            </div>

            {run?.status === 'running' && progress ? (
              <div className="mb-3">
                <div className="mb-1 flex justify-between text-xs text-slate-500">
                  <span>
                    正在执行第 {progress.current} / {progress.total} 条
                  </span>
                  <span>
                    {Math.round((progress.current / Math.max(1, progress.total)) * 100)}%
                  </span>
                </div>
                <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                  <div
                    className="h-full rounded-full bg-accent transition-all"
                    style={{ width: `${(progress.current / Math.max(1, progress.total)) * 100}%` }}
                  />
                </div>
              </div>
            ) : null}

            {run?.metrics.error ? (
              <p className="mb-3 rounded-md bg-red-50 px-3 py-2 text-xs text-red-600">
                {run.metrics.error}
              </p>
            ) : null}

            {summaries.length === 0 ? (
              <p className="py-10 text-center text-sm text-slate-400">
                还没有结果，选择配置后点击「开始评测」
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead className="bg-slate-50 text-slate-500">
                    <tr>
                      <th className="px-3 py-2 text-left font-medium">切分策略</th>
                      <th className="px-3 py-2 text-left font-medium">Rerank</th>
                      {METRIC_COLUMNS.map((column) => (
                        <th
                          key={column.key}
                          className="cursor-pointer px-3 py-2 text-right font-medium hover:text-slate-700"
                          onClick={() => {
                            setAscending(sortKey === column.key ? !ascending : false);
                            setSortKey(column.key);
                          }}
                        >
                          {column.label}
                          {sortKey === column.key ? (ascending ? ' ↑' : ' ↓') : ''}
                        </th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {summaries.map((summary) => (
                      <tr
                        key={`${summary.strategy}-${summary.rerank}`}
                        className="border-t border-slate-100"
                      >
                        <td className="px-3 py-2">
                          {STRATEGY_LABEL[summary.strategy] ?? summary.strategy}
                        </td>
                        <td className="px-3 py-2">{summary.rerank ? '开' : '关'}</td>
                        {METRIC_COLUMNS.map((column) => {
                          const value = Number(summary.metrics?.[column.key] ?? 0);
                          return (
                            <td key={column.key} className="px-3 py-2 text-right tabular-nums">
                              {column.percent ? `${(value * 100).toFixed(1)}%` : value.toFixed(1)}
                            </td>
                          );
                        })}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {run && run.results.some((item) => item.metrics.correct === false) ? (
            <div className="card p-4">
              <h2 className="mb-3 text-sm font-medium text-slate-800">Bad Case</h2>
              <div className="space-y-2">
                {run.results
                  .filter((item) => item.metrics.correct === false)
                  .slice(0, 10)
                  .map((item) => {
                    const config = (item.metrics.config ?? {}) as EvalConfig;
                    return (
                      <div key={item.id} className="rounded-lg border border-slate-200 p-3">
                        <div className="mb-1 flex gap-2 text-[11px] text-slate-400">
                          <span>
                            {STRATEGY_LABEL[config.strategy] ?? config.strategy} · Rerank{' '}
                            {config.rerank ? '开' : '关'}
                          </span>
                        </div>
                        <p className="text-xs font-medium text-slate-700">{item.question}</p>
                        <p className="mt-1 text-xs text-slate-500">期望：{item.expected_answer}</p>
                        <p className="mt-1 line-clamp-3 text-xs text-slate-500">
                          实际：{item.predicted_answer ?? '（无回答）'}
                        </p>
                      </div>
                    );
                  })}
              </div>
            </div>
          ) : null}
        </div>

        <div className="space-y-4">
          <div className="card p-4">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-medium text-slate-800">评测配置</h2>
              <span className="text-xs text-slate-400">已选 {selected.length}/6</span>
            </div>
            <div className="space-y-2">
              {DEFAULT_CONFIGS.map((config) => {
                const checked = selected.some(
                  (item) => item.strategy === config.strategy && item.rerank === config.rerank,
                );
                return (
                  <label
                    key={`${config.strategy}-${config.rerank}`}
                    className="flex cursor-pointer items-center justify-between rounded-md border border-slate-200 px-3 py-2 text-xs"
                  >
                    <span className="flex items-center gap-2">
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => toggleConfig(config)}
                        className="accent-accent"
                      />
                      {STRATEGY_LABEL[config.strategy]}
                    </span>
                    <span className={config.rerank ? 'text-accent' : 'text-slate-400'}>
                      Rerank {config.rerank ? '开' : '关'}
                    </span>
                  </label>
                );
              })}
            </div>
            <p className="mt-3 text-[11px] leading-5 text-slate-400">
              切换切分策略会重建该知识库全部切片与向量，配置越多耗时越长。
            </p>
          </div>

          <div className="card p-4">
            <div className="mb-2 flex items-center justify-between">
              <h2 className="text-sm font-medium text-slate-800">测试集</h2>
              <span className="text-xs text-slate-400">{cases.length} 条</span>
            </div>
            {cases.length === 0 ? (
              <p className="py-4 text-xs text-slate-400">
                还没有测试用例，导入 eval/dataset.sample.csv 格式的 CSV 文件。
              </p>
            ) : (
              <div className="max-h-64 space-y-2 overflow-y-auto">
                {cases.slice(0, 20).map((item) => (
                  <div key={item.id} className="rounded-md bg-slate-50 px-3 py-2">
                    <p className="text-xs text-slate-700">{item.question}</p>
                    <p className="mt-0.5 truncate text-[11px] text-slate-400">
                      {item.expected_doc ?? '未指定文档'}
                      {item.expected_page ? ` 第 ${item.expected_page} 页` : ''}
                    </p>
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="card p-4">
            <h2 className="mb-2 text-sm font-medium text-slate-800">历史记录</h2>
            {history.length === 0 ? (
              <p className="py-2 text-xs text-slate-400">暂无记录</p>
            ) : (
              <div className="space-y-1">
                {history.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => void openRun(item.id)}
                    className={`flex w-full items-center justify-between rounded-md px-2 py-2 text-xs hover:bg-slate-50 ${
                      run?.id === item.id ? 'bg-accent-soft text-accent' : 'text-slate-600'
                    }`}
                  >
                    <span>第 {item.id} 次</span>
                    <span className="text-[11px] text-slate-400">
                      {item.status === 'running' ? '进行中' : item.status === 'done' ? '已完成' : '失败'}
                    </span>
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
