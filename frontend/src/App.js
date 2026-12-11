import "@/App.css";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthenticateWithRedirectCallback, Show, SignIn, SignUp } from "@clerk/react";
import { Toaster } from "@/components/ui/sonner";
import ClerkAuthProvider from "@/components/auth/ClerkAuthProvider";
import AppShell from "@/components/layout/AppShell";
import { ApiProvider } from "@/lib/api";
import Landing from "@/pages/Landing";
import Dashboard from "@/pages/Dashboard";
import ResourceList from "@/pages/ResourceList";
import RecordDetail from "@/pages/RecordDetail";
import DocEditor from "@/pages/DocEditor";
import DealsBoard from "@/pages/DealsBoard";
import Approvals from "@/pages/Approvals";
import { ReportCatalog, ReportView } from "@/pages/Reports";
import Users from "@/pages/Users";
import Settings from "@/pages/Settings";
import Stock from "@/pages/Stock";
import MyHR from "@/pages/MyHR";
import OrgChart from "@/pages/OrgChart";
import Platform from "@/pages/Platform";
import Billing from "@/pages/Billing";
import Form16 from "@/pages/Form16";
import Inbox from "@/pages/Inbox";
import Branding from "@/pages/Branding";
import SsoSettings from "@/pages/SsoSettings";
import MasterData from "@/pages/MasterData";
import BankRec from "@/pages/BankRec";
import Compliance from "@/pages/Compliance";
import GstReturns from "@/pages/GstReturns";
import RouteMap from "@/pages/RouteMap";
import Gate from "@/pages/Gate";
import VendorPortal from "@/pages/VendorPortal";
import MyCard from "@/pages/MyCard";
import PublicVisit from "@/pages/reception/PublicVisit";
import MilestoneAccept from "@/pages/MilestoneAccept";
import SupportSettings from "@/pages/SupportSettings";
import ReceptionDesk from "@/pages/reception/ReceptionDesk";
import { Kiosk, VerifyVisit, VisitorPassPrint } from "@/pages/reception/PassPrint";
import MyVisits from "@/pages/MyVisits";
import IdCardDesign from "@/pages/IdCardDesign";
import { IdCardPrint, VerifyId } from "@/pages/IdCardPrint";
import SsoTicket from "@/components/auth/SsoTicket";
import SsoSignIn from "@/components/auth/SsoSignIn";

function Protected({ children }) {
  return (
    <>
      <Show when="signed-in"><ApiProvider>{children}</ApiProvider></Show>
      <Show when="signed-out"><Navigate to="/sign-in" replace /></Show>
    </>
  );
}

function AuthPage({ children }) {
  return (
    <div className="grain flex min-h-screen items-center justify-center bg-slate-50 p-4">
      <div className="flex flex-col items-center gap-6">
        <div className="flex items-center gap-2.5">
          <div className="grid h-9 w-9 place-items-center rounded-md bg-yellow-500 font-black text-slate-900">EC</div>
          <span className="text-lg font-bold text-slate-900">Enterprise Connect</span>
        </div>
        {children}
      </div>
    </div>
  );
}

function Home() {
  return (
    <>
      <Show when="signed-in"><Navigate to="/app" replace /></Show>
      <Show when="signed-out"><Landing /></Show>
    </>
  );
}

function App() {
  return (
    <div className="App">
      <BrowserRouter>
        <Routes>
        <Route path="/my-card" element={<MyCard />} />
        <Route path="*" element={
        <ClerkAuthProvider>
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/sign-in/*" element={<AuthPage><SsoSignIn /><SignIn routing="path" path="/sign-in" signUpUrl="/sign-up" withSignUp /></AuthPage>} />
            <Route path="/sso-ticket" element={<AuthPage><SsoTicket /></AuthPage>} />
            <Route path="/sso-callback" element={<AuthPage><AuthenticateWithRedirectCallback signInFallbackRedirectUrl="/app" signUpFallbackRedirectUrl="/app" /><p className="text-sm text-slate-500" data-testid="sso-callback-text">Completing sign-in…</p></AuthPage>} />
            <Route path="/sign-up/*" element={<AuthPage><SignUp routing="path" path="/sign-up" signInUrl="/sign-in" /></AuthPage>} />
            <Route path="/verify/id/:token" element={<VerifyId />} />
            <Route path="/vendor-onboarding/:token" element={<VendorPortal />} />
            <Route path="/print/id-card/:id" element={<Protected><IdCardPrint /></Protected>} />
            <Route path="/print/visitor-pass/:id" element={<Protected><VisitorPassPrint /></Protected>} />
            <Route path="/reception/kiosk" element={<Protected><Kiosk /></Protected>} />
            <Route path="/visit/invite/:token" element={<PublicVisit />} />
            <Route path="/visit/:siteToken" element={<PublicVisit />} />
            <Route path="/verify/visit/:token" element={<VerifyVisit />} />
            <Route path="/accept/milestone/:token" element={<MilestoneAccept />} />
            <Route path="/app" element={<Protected><AppShell /></Protected>}>
              <Route index element={<Dashboard />} />
              <Route path="approvals" element={<Approvals />} />
              <Route path="inbox" element={<Inbox />} />
              <Route path="admin/branding" element={<Branding />} />
              <Route path="admin/sso" element={<SsoSettings />} />
              <Route path="admin/master-data" element={<MasterData />} />
              <Route path="finance/bank" element={<BankRec />} />
              <Route path="compliance" element={<Compliance />} />
              <Route path="compliance/gst" element={<GstReturns />} />
              <Route path="field" element={<MyVisits />} />
              <Route path="field/map" element={<RouteMap />} />
              <Route path="gate" element={<Gate />} />
              <Route path="reception" element={<ReceptionDesk />} />
              <Route path="support/settings" element={<SupportSettings />} />
              <Route path="hr/id-card-design" element={<IdCardDesign />} />
              <Route path="reports" element={<ReportCatalog />} />
              <Route path="reports/:rid" element={<ReportView />} />
              <Route path="admin/users" element={<Users />} />
              <Route path="admin/settings" element={<Settings />} />
              <Route path="inventory/stock" element={<Stock />} />
              <Route path="hr/me" element={<MyHR />} />
              <Route path="hr/org-chart" element={<OrgChart />} />
              <Route path="platform" element={<Platform />} />
              <Route path="billing" element={<Billing />} />
              <Route path="hr/form16" element={<Form16 />} />
              <Route path="deals/board" element={<DealsBoard />} />
              <Route path=":entity" element={<ResourceList />} />
              <Route path=":entity/new" element={<DocEditor />} />
              <Route path=":entity/:id/edit" element={<DocEditor />} />
              <Route path=":entity/:id" element={<RecordDetail />} />
            </Route>
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
          <Toaster richColors position="top-right" />
        </ClerkAuthProvider>
        } />
        </Routes>
      </BrowserRouter>
    </div>
  );
}

export default App;
