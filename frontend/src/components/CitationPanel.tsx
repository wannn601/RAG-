import { useEffect, useRef } from 'react';
import type { Citation } from '../types';

interface Props {
  citations: Citation[];
  activeIndex: number | null;
  onSelect: (index: number) => void;
}

export default function CitationPanel({ citations, activeIndex, onSelect }: Props) {
  const refs = useRef<Record<number, HTMLDivElement | null>>({});

  useEffect(() => {
    if (activeIndex === null) return;
    refs.current[activeIndex]?.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  }, [activeIndex]);

  return (
    <aside className="flex h-full w-80 shrink-0 flex-col border-l border-slate-200 bg-white">
      <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
        <h2 className="text-sm font-medium text-slate-800">引用片段</h2>
        <span className="text-xs text-slate-400">{citations.length} 条</span>
      </div>
      <div className="flex-1 overflow-y-auto p-3">
        {citations.length === 0 ? (
          <p className="px-1 py-6 text-center text-xs leading-6 text-slate-400">
            回答中的引用角标对应这里的原文片段，
            <br />
            点击角标可定位。
          </p>
        ) : (
          <div className="space-y-2">
            {citations.map((citation) => {
              const active = citation.index === activeIndex;
              return (
                <div
                  key={citation.index}
                  ref={(element) => {
                    refs.current[citation.index] = element;
                  }}
                  onClick={() => onSelect(citation.index)}
                  className={`cursor-pointer rounded-lg border p-3 transition-colors ${
                    active
                      ? 'border-accent bg-accent-soft'
                      : 'border-slate-200 bg-white hover:border-slate-300'
                  }`}
                >
                  <div className="mb-1 flex items-center gap-2 text-xs text-slate-500">
                    <span className="inline-flex h-4 min-w-4 items-center justify-center rounded bg-accent px-1 text-[10px] font-semibold text-white">
                      {citation.index}
                    </span>
                    <span className="truncate" title={citation.filename}>
                      {citation.filename}
                    </span>
                    {citation.page_no ? <span>第 {citation.page_no} 页</span> : null}
                  </div>
                  <p className="line-clamp-5 whitespace-pre-wrap text-xs leading-6 text-slate-600">
                    {citation.content}
                  </p>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </aside>
  );
}
