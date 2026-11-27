import { Component, lazy, Suspense, useEffect, type ReactNode } from 'react';
import { BrowserRouter, Link, Route, Routes, useLocation } from 'react-router';
import { AnalysisProvider } from '../context/AnalysisContext';
import { LandingPage } from './pages/LandingPage';

const Onboard = lazy(() => import('./pages/OnboardPage').then(value => ({ default: value.OnboardPage })));
const Upload = lazy(() => import('./pages/UploadPage').then(value => ({ default: value.UploadPage })));
const Dashboard = lazy(() => import('./pages/AnalysisDashboard').then(value => ({ default: value.AnalysisDashboard })));
const Details = lazy(() => import('./pages/BiasDetails').then(value => ({ default: value.BiasDetails })));
const WhatIf = lazy(() => import('./pages/WhatIfExplorer').then(value => ({ default: value.WhatIfExplorer })));
const Report = lazy(() => import('./pages/ReportExport').then(value => ({ default: value.ReportExport })));
const History = lazy(() => import('./pages/HistoryPage').then(value => ({ default: value.HistoryPage })));

class RouteBoundary extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    return this.state.failed ? <main className="audit-shell" id="main-content"><h1>Parity could not open this screen</h1>
      <p role="alert">Reload the page or open a saved audit.</p>
      <div className="audit-actions"><button className="audit-button" onClick={() => location.reload()}>Reload page</button>
        <Link className="audit-link" to="/app/history">Recent audits</Link></div>
    </main> : this.props.children;
  }
}

function AppRoutes() {
  const location = useLocation();
  useEffect(() => { if (!location.hash) window.scrollTo(0, 0); }, [location.pathname, location.hash]);
  return <RouteBoundary key={location.pathname}><Suspense fallback={<main className="audit-shell"><p role="status">Loading Parity…</p></main>}>
    <Routes>
      <Route path="/" element={<LandingPage />} />
      <Route path="/app/onboard" element={<Onboard />} />
      <Route path="/app/upload" element={<Upload />} />
      <Route path="/app/history" element={<History />} />
      {['/app/analysis', '/app/analyses/:id'].flatMap(base => [
        <Route key={base} path={base} element={<Dashboard />} />,
        <Route key={base + 'details'} path={base + '/details'} element={<Details />} />,
        <Route key={base + 'whatif'} path={base + '/whatif'} element={<WhatIf />} />,
        <Route key={base + 'report'} path={base + '/report'} element={<Report />} />,
      ])}
      <Route path="*" element={<main className="audit-shell"><h1>Page unavailable</h1>
        <Link className="audit-link" to="/app/history">Open Recent audits</Link></main>} />
    </Routes>
  </Suspense></RouteBoundary>;
}

export default function App() {
  return <BrowserRouter><AnalysisProvider><AppRoutes /></AnalysisProvider></BrowserRouter>;
}
