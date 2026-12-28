import { Navigate, Outlet } from "react-router-dom";
import { getToken, getUser } from "../shared/api/client";

type Props = {
  /** When set, the signed-in user needs at least one of these roles. */
  roles?: string[];
};

export function RequireAuth({ roles }: Props) {
  if (!getToken()) return <Navigate to="/login" replace />;
  if (roles && !(getUser()?.roles || []).some((r) => roles.includes(r))) {
    return <Navigate to="/" replace />;
  }
  return <Outlet />;
}
