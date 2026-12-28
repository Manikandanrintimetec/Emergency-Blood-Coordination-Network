import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { clearAuth, getUser } from "../shared/api/client";

export function StaffShell() {
  const user = getUser();
  const nav = useNavigate();
  const roles = user?.roles || [];

  function logout() {
    clearAuth();
    nav("/login");
  }

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          EBCN
          <small>{user?.hospital_name || "Network"}</small>
        </div>
        <nav className="nav">
          <NavLink to="/" end>
            Home
          </NavLink>
          {(roles.includes("hospital_admin") || roles.includes("platform_admin")) && (
            <NavLink to="/admin">Admin</NavLink>
          )}
        </nav>
        <div style={{ marginTop: "2rem" }}>
          <div className="page-sub">{user?.full_name}</div>
          <button className="btn" onClick={logout} type="button">
            Sign out
          </button>
        </div>
      </aside>
      <main className="main">
        <Outlet />
      </main>
    </div>
  );
}
