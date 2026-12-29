import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StaffShell } from "./app/StaffShell";
import { RequireAuth } from "./app/RequireAuth";
import { LoginPage } from "./features/auth/LoginPage";
import { AccountPage } from "./features/auth/AccountPage";
import { DashboardPage } from "./features/dashboard/DashboardPage";
import { InventoryPage } from "./features/inventory/InventoryPage";
import { RequestsPage } from "./features/requests/RequestsPage";
import { RequestDetailPage } from "./features/requests/RequestDetailPage";
import { VerifyQueuePage } from "./features/requests/VerifyQueuePage";
import { OffersPage } from "./features/offers/OffersPage";
import { AdminPage } from "./features/admin/AdminPage";
import { TrackPage } from "./features/public/TrackPage";
import { PublicRequestPage } from "./features/public/PublicRequestPage";
import { PledgePage } from "./features/public/PledgePage";
import { TransfersPage } from "./features/transfers/TransfersPage";
import { ClinicalReleasePage } from "./features/clinical/ClinicalReleasePage";
import { DonorPage } from "./features/donors/DonorPage";
import { DonorRegisterPage } from "./features/donors/DonorRegisterPage";
import { DonationLabPage } from "./features/donations/DonationLabPage";
import { AuditPage } from "./features/audit/AuditPage";
import { AssistantPage } from "./features/assistant/AssistantPage";

const qc = new QueryClient();
const HOSPITAL_STAFF = ["blood_bank_officer", "hospital_admin"];
const STOCK_VIEW = [...HOSPITAL_STAFF, "lab_technician"];

export default function App() {
  return (
    <QueryClientProvider client={qc}>
      <BrowserRouter>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/track" element={<TrackPage />} />
          <Route path="/track/:token" element={<TrackPage />} />
          <Route path="/public/request" element={<PublicRequestPage />} />
          <Route path="/share/:token" element={<PledgePage />} />
          <Route path="/donor/register" element={<DonorRegisterPage />} />
          <Route element={<RequireAuth />}>
            <Route element={<StaffShell />}>
              <Route path="/" element={<DashboardPage />} />
              <Route path="/account" element={<AccountPage />} />
              <Route element={<RequireAuth roles={STOCK_VIEW} />}>
                <Route path="/inventory" element={<InventoryPage />} />
              </Route>
              <Route element={<RequireAuth roles={HOSPITAL_STAFF} />}>
                <Route path="/verify" element={<VerifyQueuePage />} />
                <Route path="/offers" element={<OffersPage />} />
                <Route path="/transfers" element={<TransfersPage />} />
              </Route>
              <Route element={<RequireAuth roles={[...HOSPITAL_STAFF, "medical_officer"]} />}>
                <Route path="/requests" element={<RequestsPage />} />
                <Route path="/requests/:id" element={<RequestDetailPage />} />
              </Route>
              <Route element={<RequireAuth roles={["medical_officer"]} />}>
                <Route path="/clinical-release" element={<ClinicalReleasePage />} />
              </Route>
              <Route element={<RequireAuth roles={["donor"]} />}>
                <Route path="/donor" element={<DonorPage />} />
              </Route>
              <Route element={<RequireAuth roles={["blood_bank_officer", "medical_officer", "lab_technician"]} />}>
                <Route path="/donations" element={<DonationLabPage />} />
              </Route>
              <Route element={<RequireAuth roles={["hospital_admin", "platform_admin"]} />}>
                <Route path="/admin" element={<AdminPage />} />
              </Route>
              <Route element={<RequireAuth roles={[...HOSPITAL_STAFF, "medical_officer", "platform_admin"]} />}>
                <Route path="/audit" element={<AuditPage />} />
                <Route path="/assistant" element={<AssistantPage />} />
              </Route>
            </Route>
          </Route>
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
