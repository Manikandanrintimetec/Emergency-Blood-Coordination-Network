import { Navigate, Outlet } from "react-router-dom";
import { getToken } from "../shared/api/client";

export function RequireAuth() {
  if (!getToken()) return <Navigate to="/login" replace />;
  return <Outlet />;
}
