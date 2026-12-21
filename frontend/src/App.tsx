import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StaffShell } from "./app/StaffShell";
import { RequireAuth } from "./app/RequireAuth";
import { LoginPage } from "./features/auth/LoginPage";
import { AdminPage } from "./features/admin/AdminPage";
import { getUser } from "./shared/api/client";

const qc = new QueryClient();

function HomePage() {
  const user = getUser();
  return (
    <div>
      <h1 className="page-title">Welcome, {user?.full_name}</h1>
      <p className="page-sub">Signed in as {user?.roles.join(", ")}.</p>
      <p className="page-sub">More screens arrive in later updates.</p>
    </div>
  );
}

export default function App() {
  return (
    <QueryClientProvider client={qc}>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route element={<RequireAuth />}>
            <Route element={<StaffShell />}>
              <Route path="/" element={<HomePage />} />
              <Route path="/admin" element={<AdminPage />} />
            </Route>
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
