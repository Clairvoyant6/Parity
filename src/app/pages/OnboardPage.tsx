import { Link, useNavigate } from 'react-router';
import { ArrowRight, BarChart3, Database, GitBranch } from 'lucide-react';
import { blankConfig, useAnalysis } from '../../context/AnalysisContext';
import type { Mode } from '../../types/analysis';
import { Navbar } from '../components/Navbar';

export const modes = [
  { id: 'outcomes', name: 'Dataset outcomes', icon: Database, description: 'Compare observed events across groups.' },
  { id: 'decisions', name: 'Existing decisions or scores', icon: GitBranch, description: 'Audit supplied decisions or a score at a cutoff. Add outcomes to measure errors.' },
  { id: 'baseline', name: 'Train a baseline', icon: BarChart3, description: 'Fit a random forest with approved features and measure on held-out rows.' },
] as const;

export function OnboardPage() {
  const { draft, setDraft } = useAnalysis();
  const navigate = useNavigate();
  function choose(mode: Mode) {
    setDraft({ file: null, preview: null, config: blankConfig(mode, draft.config.domain) });
    navigate('/app/upload');
  }
  return <>
    <Navbar variant="app" />
    <main className="audit-shell" id="main-content">
      <header className="audit-header"><h1>What are you auditing?</h1>
        <p>Choose where the event or decision comes from.</p></header>
      <div className="audit-grid audit-grid--three">
        {modes.map(({ id, name, description, icon: Icon }) => <button key={id} className="audit-mode" onClick={() => choose(id)}>
          <Icon size={24} aria-hidden="true" /><strong>{name}</strong><span>{description}</span><ArrowRight size={20} aria-hidden="true" />
        </button>)}
      </div>
      <p className="audit-action"><Link className="audit-link" to="/app/upload#demo-datasets">Browse demo datasets</Link></p>
    </main>
  </>;
}
