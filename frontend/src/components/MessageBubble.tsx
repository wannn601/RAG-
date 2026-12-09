import ReactMarkdown from 'react-markdown';
import type { ChatMessage } from '../types';

interface Props {
  message: ChatMessage;
  onCite: (index: number) => void;
}

/** 把回答里的 [n] 转成 Markdown 链接，渲染成可点击的引用角标。 */
function linkifyCitations(content: string, indices: Set<number>): string {
  return content.replace(/\[(\d{1,3})\]/g, (match, digits: string) => {
    const index = Number(digits);
    if (!indices.has(index)) return match;
    return `[[${index}]](#cite-${index})`;
  });
}

export default function MessageBubble({ message, onCite }: Props) {
  const isUser = message.role === 'user';
  const citationIndices = new Set(message.citations.map((item) => item.index));
  const content = isUser ? message.content : linkifyCitations(message.content, citationIndices);

  return (
    <div className={`flex ${isUser ? 'justify-end' : 'justify-start'}`}>
      <div
        className={
          isUser
            ? 'max-w-[80%] rounded-2xl rounded-br-sm bg-accent px-4 py-2.5 text-sm leading-7 text-white'
            : 'max-w-[85%] rounded-2xl rounded-bl-sm border border-slate-200 bg-white px-4 py-3'
        }
      >
        {message.pending && !message.content ? (
          <div className="flex items-center gap-1 py-1.5">
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-slate-400" />
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-slate-400 [animation-delay:150ms]" />
            <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-slate-400 [animation-delay:300ms]" />
            <span className="ml-2 text-xs text-slate-400">思考中</span>
          </div>
        ) : isUser ? (
          <p className="whitespace-pre-wrap">{content}</p>
        ) : (
          <div className="markdown-body">
            <ReactMarkdown
              components={{
                a: ({ href, children }) => {
                  if (href && href.startsWith('#cite-')) {
                    const index = Number(href.replace('#cite-', ''));
                    return (
                      <button
                        type="button"
                        className="cite-link"
                        onClick={() => onCite(index)}
                        title={`查看引用 ${index}`}
                      >
                        {children}
                      </button>
                    );
                  }
                  return (
                    <a href={href} target="_blank" rel="noreferrer" className="text-accent underline">
                      {children}
                    </a>
                  );
                },
              }}
            >
              {content}
            </ReactMarkdown>
          </div>
        )}

        {message.error ? (
          <p className="mt-1 text-xs text-red-600">生成失败：{message.error}</p>
        ) : null}

        {!isUser && !message.pending && message.latency_ms ? (
          <div className="mt-2 flex gap-3 text-[11px] text-slate-400">
            <span>耗时 {(message.latency_ms / 1000).toFixed(1)}s</span>
            {message.prompt_tokens !== undefined ? (
              <span>
                token {(message.prompt_tokens ?? 0) + (message.completion_tokens ?? 0)}
              </span>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}
