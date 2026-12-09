import { useRef, useState } from 'react';

interface Props {
  onUpload: (file: File) => Promise<void>;
}

const ACCEPT = '.pdf,.docx,.md,.txt';
const ALLOWED = ['pdf', 'docx', 'md', 'txt'];

export default function UploadBox({ onUpload }: Props) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState('');

  const handleFile = async (file: File | undefined) => {
    if (!file) return;
    const ext = file.name.split('.').pop()?.toLowerCase() ?? '';
    if (!ALLOWED.includes(ext)) {
      setError('仅支持 PDF、DOCX、MD、TXT 文件');
      return;
    }
    setError('');
    setUploading(true);
    try {
      await onUpload(file);
    } catch (err) {
      setError(err instanceof Error ? err.message : '上传失败');
    } finally {
      setUploading(false);
      if (inputRef.current) inputRef.current.value = '';
    }
  };

  return (
    <div>
      <div
        role="button"
        tabIndex={0}
        onClick={() => inputRef.current?.click()}
        onKeyDown={(event) => {
          if (event.key === 'Enter' || event.key === ' ') inputRef.current?.click();
        }}
        onDragOver={(event) => {
          event.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          event.preventDefault();
          setDragging(false);
          void handleFile(event.dataTransfer.files?.[0]);
        }}
        className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-8 text-center transition-colors ${
          dragging ? 'border-accent bg-accent-soft' : 'border-slate-200 bg-white hover:border-slate-300'
        }`}
      >
        <p className="text-sm text-slate-700">
          {uploading ? '正在上传…' : '点击选择文件，或把文档拖到这里'}
        </p>
        <p className="mt-1 text-xs text-slate-400">支持 PDF / DOCX / MD / TXT，单个文件最大 50MB</p>
        <input
          ref={inputRef}
          type="file"
          accept={ACCEPT}
          className="hidden"
          onChange={(event) => void handleFile(event.target.files?.[0])}
        />
      </div>
      {error ? <p className="mt-2 text-xs text-red-600">{error}</p> : null}
    </div>
  );
}
