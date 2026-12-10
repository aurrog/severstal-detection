import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useEffect } from "react";
import { Layout } from "./components/Layout";
import { ProtectedRoute } from "./components/ProtectedRoute";
import { FramePage, LinePage, RunPage } from "./pages/InspectionPages";
import { LinesPage } from "./pages/LinesPage";
import { LoginPage } from "./pages/LoginPage";
import { UploadsPage } from "./pages/UploadsPage";
import { AnalyticsPage, JournalPage } from "./pages/ReportsPages";
import { UsersPage } from "./pages/UsersPage";
import { ModelsPage } from "./pages/ModelsPage";

export function App() {
  const { pathname } = useLocation();
  useEffect(() => { window.scrollTo(0, 0); }, [pathname]);

  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/login" element={<LoginPage />} />
        <Route element={<ProtectedRoute />}>
          <Route path="/" element={<LinesPage />} />
          <Route path="/lines/:lineId" element={<LinePage key={pathname} />} />
          <Route path="/runs/:runId" element={<RunPage />} />
          <Route path="/frames/:frameId" element={<FramePage key={pathname} />} />
          <Route path="/uploads" element={<UploadsPage />} />
          <Route path="/journal" element={<JournalPage />} />
          <Route path="/analytics" element={<AnalyticsPage />} />
          <Route path="/users" element={<UsersPage />} />
          <Route path="/models" element={<ModelsPage />} />
        </Route>
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
