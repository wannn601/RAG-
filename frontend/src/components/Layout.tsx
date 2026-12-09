import { useEffect, useState } from 'react';
import { Link, Outlet, useLocation, useNavigate } from 'react-router-dom';
import { api, clearToken } from '../api';
import type { User } from '../types';

export default function Layout() {
  const navigate = useNavigate();
  const location = useLocation();
  const [user, setUser] = useState<User | null>(null);

  useEffect(() => {
    api
      .me()
      .then(setUser)
      .catch(() => {
        /* 401 已由 api 层处理跳转 */
      });
  }, []);

  const logout = () => {
    clearToken();
    navigate('/login', { replace: true });
  };

  const isKbActive = location.pathname.startsWith('/kb');

  return (
    <div className="flex min-h-full flex-col bg-slate-50">
      <header className="border-b border-slate-200 bg-white">
        <div className="mx-auto flex h-14 max-w-screen-2xl items-center justify-between px-6">
          <div className="flex items-center gap-6">
            <Link to="/kb" className="text-sm font-semibold text-slate-900">
              智能知识库问答
            </Link>
            <nav className="flex items-center gap-1 text-sm">
              <Link
                to="/kb"
                className={`rounded-md px-3 py-1.5 ${
                  isKbActive ? 'bg-accent-soft text-accent' : 'text-slate-600 hover:bg-slate-100'
                }`}
              >
                知识库
              </Link>
            </nav>
          </div>
          <div className="flex items-center gap-3 text-sm text-slate-500">
            {user ? <span>{user.email}</span> : null}
            <button type="button" className="btn-ghost" onClick={logout}>
              退出登录
            </button>
          </div>
        </div>
      </header>
      <main className="mx-auto w-full max-w-screen-2xl flex-1 px-6 py-6">
        <Outlet />
      </main>
    </div>
  );
}
