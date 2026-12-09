import type { ReactElement } from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import Layout from './components/Layout';
import { getToken } from './api';
import Chat from './pages/Chat';
import EvalPage from './pages/Eval';
import KbDetail from './pages/KbDetail';
import KbList from './pages/KbList';
import Login from './pages/Login';

function RequireAuth({ children }: { children: ReactElement }) {
  if (!getToken()) {
    return <Navigate to="/login" replace />;
  }
  return children;
}

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route
        path="/"
        element={
          <RequireAuth>
            <Layout />
          </RequireAuth>
        }
      >
        <Route index element={<Navigate to="/kb" replace />} />
        <Route path="kb" element={<KbList />} />
        <Route path="kb/:id" element={<KbDetail />} />
        <Route path="chat/:kbId" element={<Chat />} />
        <Route path="eval/:kbId" element={<EvalPage />} />
      </Route>
      <Route path="*" element={<Navigate to="/kb" replace />} />
    </Routes>
  );
}
