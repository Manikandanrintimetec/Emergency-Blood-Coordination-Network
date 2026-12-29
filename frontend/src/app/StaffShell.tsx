import { NavLink, Outlet, useNavigate } from "react-router-dom";
import { clearAuth, getUser } from "../shared/api/client";
import { NotificationBell } from "../features/notifications/NotificationBell";

export function StaffShell() {
  const user = getUser();
  const nav = useNavigate();
  const roles = user?.roles || [];
  const isLab = roles.includes("lab_technician");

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
            Dashboard
          </NavLink>
          {(roles.includes("blood_bank_officer") || roles.includes("hospital_admin")) && (
            <>
              <NavLink to="/inventory">Inventory</NavLink>
              <NavLink to="/requests">Requests</NavLink>
              <NavLink to="/verify">Verify family</NavLink>
              <NavLink to="/offers">Offers</NavLink>
              <NavLink to="/transfers">Transfers</NavLink>
            </>
          )}
          {isLab && !roles.includes("blood_bank_officer") && !roles.includes("hospital_admin") && (
            <NavLink to="/inventory">Inventory</NavLink>
          )}
          {roles.includes("medical_officer") && (
            <>
              <NavLink to="/requests">Requests</NavLink>
              <NavLink to="/clinical-release">Clinical release</NavLink>
            </>
          )}
          {(roles.includes("blood_bank_officer") || roles.includes("medical_officer") || isLab) && (
            <NavLink to="/donations">Donation lab</NavLink>
          )}
          {roles.includes("donor") && <NavLink to="/donor">My donations</NavLink>}
          {(roles.includes("hospital_admin") || roles.includes("platform_admin")) && (
            <NavLink to="/admin">Admin</NavLink>
          )}
          {(roles.includes("blood_bank_officer") ||
            roles.includes("medical_officer") ||
            roles.includes("hospital_admin") ||
            roles.includes("platform_admin")) && (
            <>
              <NavLink to="/assistant">Assistant</NavLink>
              <NavLink to="/audit">Audit</NavLink>
            </>
          )}
        </nav>
        <NotificationBell />
        <div style={{ marginTop: "2rem" }}>
          <div className="page-sub">{user?.full_name}</div>
          <div className="row">
            <NavLink className="btn" to="/account">
              Change password
            </NavLink>
            <button className="btn" onClick={logout} type="button">
              Sign out
            </button>
          </div>
        </div>
      </aside>
      <main className="main">
        <Outlet />
      </main>
    </div>
  );
}
