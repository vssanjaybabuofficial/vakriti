import { lazy, Suspense } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "../auth/AuthContext";
import { homePath } from "../auth/guards";
import LoginPage from "../auth/LoginPage";
import { RequireRole } from "../auth/RequireRole";
import { Skeleton } from "../components/ui";
import AppShell from "../layout/AppShell";
import { NoAccessPage, NotFoundPage } from "../features/common/MiscPages";

const TodayPage = lazy(() => import("../features/csc/TodayPage"));
const ClientsPage = lazy(() => import("../features/csc/ClientsPage"));
const ClientProfilePage = lazy(() => import("../features/csc/ClientProfilePage"));
const ImportWizardPage = lazy(() => import("../features/csc/ImportWizardPage"));
const NotificationsPage = lazy(() => import("../features/csc/NotificationsPage"));
const PortalLinkedPage = lazy(() => import("../features/csc/PortalLinkedPage"));
const CaseWorkspacePage = lazy(() => import("../features/case/CaseWorkspacePage"));
const SettingsPage = lazy(() => import("../features/common/SettingsPage"));
const OverviewPage = lazy(() => import("../features/officer/OverviewPage"));
const AnalyticsPage = lazy(() => import("../features/officer/AnalyticsPage"));
const UsersPage = lazy(() => import("../features/officer/UsersPage"));
const FlagsPage = lazy(() => import("../features/officer/FlagsPage"));
const HeldCasesPage = lazy(() => import("../features/officer/HeldCasesPage"));
const PoliciesPage = lazy(() => import("../features/officer/PoliciesPage"));
const PolicyDetailPage = lazy(() => import("../features/officer/PolicyDetailPage"));
const AuditPage = lazy(() => import("../features/officer/AuditPage"));
const AdminOfficersPage = lazy(() => import("../features/officer/AdminOfficersPage"));
const CitizenHomePage = lazy(() => import("../features/citizen/CitizenHomePage"));
const CitizenApplicationsPage = lazy(() => import("../features/citizen/CitizenApplicationsPage"));
const CitizenProfilePage = lazy(() => import("../features/citizen/CitizenProfilePage"));

function Home() {
  const { status, me } = useAuth();
  if (status === "loading") return <div className="boot"><Skeleton lines={4} /></div>;
  return <Navigate to={me ? homePath(me.role) : "/login"} replace />;
}

const fallback = <div className="page"><Skeleton lines={5} /></div>;

export default function App() {
  return (
    <Suspense fallback={fallback}>
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/login" element={<LoginPage />} />
        <Route path="/no-access" element={<NoAccessPage />} />
        <Route path="/portal-linked" element={<RequireRole><PortalLinkedPage /></RequireRole>} />
        <Route path="/my" element={<RequireRole><AppShell area="citizen" /></RequireRole>}>
          <Route index element={<Navigate to="home" replace />} />
          <Route path="home" element={<CitizenHomePage />} />
          <Route path="applications" element={<CitizenApplicationsPage />} />
          <Route path="cases/:caseId" element={<CaseWorkspacePage />} />
          <Route path="notifications" element={<NotificationsPage />} />
          <Route path="profile" element={<CitizenProfilePage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Route>
        <Route path="/csc" element={<RequireRole><AppShell area="csc" /></RequireRole>}>
          <Route index element={<Navigate to="today" replace />} />
          <Route path="today" element={<TodayPage />} />
          <Route path="clients" element={<ClientsPage />} />
          <Route path="clients/:clientId" element={<ClientProfilePage />} />
          <Route path="cases/:caseId" element={<CaseWorkspacePage />} />
          <Route path="import" element={<ImportWizardPage />} />
          <Route path="notifications" element={<NotificationsPage />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="*" element={<NotFoundPage />} />
        </Route>
        <Route path="/officer" element={<RequireRole><AppShell area="officer" /></RequireRole>}>
          <Route index element={<Navigate to="overview" replace />} />
          <Route path="overview" element={<OverviewPage />} />
          <Route path="analytics" element={<AnalyticsPage />} />
          <Route path="users" element={<UsersPage />} />
          <Route path="flags" element={<FlagsPage />} />
          <Route path="held" element={<HeldCasesPage />} />
          <Route path="policies" element={<PoliciesPage />} />
          <Route path="policies/:policyId" element={<PolicyDetailPage />} />
          <Route path="audit" element={<AuditPage />} />
          <Route path="settings" element={<SettingsPage />} />
          <Route path="admin/officers" element={<RequireRole><AdminOfficersPage /></RequireRole>} />
          <Route path="*" element={<NotFoundPage />} />
        </Route>
        <Route path="*" element={<NotFoundPage />} />
      </Routes>
    </Suspense>
  );
}
