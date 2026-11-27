import { lazy, Suspense, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router';
import { ArrowRight, Database, GitBranch, ChartNoAxesColumn } from 'lucide-react';
import { Navbar } from '../components/Navbar';
import { Footer } from '../components/sections/Footer';

const Calculator = lazy(() => import('../components/sections/BiasCalculator').then(value => ({ default: value.BiasCalculator })));
const modes = [
  { title: 'Dataset outcomes', copy: 'Compare observed event rates in a CSV.', icon: Database },
  { title: 'Existing decisions or scores', copy: 'Measure supplied decisions and, when you have observed outcomes, compare error rates.', icon: GitBranch },
  { title: 'Train a baseline', copy: 'Approve the input features and measure a random forest on held-out rows.', icon: ChartNoAxesColumn },
];

export function LandingPage() {
  const worked = useRef<HTMLElement>(null);
  const [showCalculator, setShowCalculator] = useState(false);
  useEffect(() => {
    const observer = new IntersectionObserver(([entry]) => {
      if (entry.isIntersecting) { setShowCalculator(true); observer.disconnect(); }
    }, { rootMargin: '120px' });
    if (worked.current) observer.observe(worked.current);
    return () => observer.disconnect();
  }, []);

  return <>
    <Navbar variant="marketing" />
    <main id="main-content">
      <section className="parity-landing-hero">
        <div className="parity-landing-inner">
          <div>
            <h1>Audit decisions.<br /><span>See who is affected.</span></h1>
            <p>Upload a CSV, compare outcomes across groups, and save an audit you can reopen and verify.</p>
            <div className="audit-actions">
              <Link className="audit-button" to="/app/onboard">Start an audit <ArrowRight size={18} aria-hidden="true" /></Link>
              <Link className="audit-button dark-secondary" to="/app/upload#demo-datasets">Browse demo datasets</Link>
            </div>
          </div>
          <figure className="parity-example">
            <figcaption>Worked example · supplied decisions</figcaption>
            <h2>Selection by group</h2>
            <div className="parity-example-row"><span>Group A</span><strong>8 of 20 · 40%</strong></div>
            <div className="audit-track" aria-hidden="true"><span style={{ width: '40%' }} /></div>
            <div className="parity-example-row"><span>Group B</span><strong>4 of 20 · 20%</strong></div>
            <div className="audit-track" aria-hidden="true"><span style={{ width: '20%' }} /></div>
            <dl><div><dt>Selection gap</dt><dd>20 pp</dd></div><div><dt>Between-groups ratio</dt><dd>0.50</dd></div></dl>
            <a href="#worked-example">Check the arithmetic <ArrowRight size={15} aria-hidden="true" /></a>
          </figure>
        </div>
      </section>
      <section className="parity-landing-section" id="how-it-works">
        <header className="audit-header"><h2>Choose what to measure</h2>
          <p>Parity records the predictor, evaluation rows, group counts, and settings behind each result.</p></header>
        <div className="audit-grid audit-grid--three">{modes.map(({ title, copy, icon: Icon }) =>
          <article className="audit-panel" key={title}><Icon size={25} aria-hidden="true" /><h3>{title}</h3><p>{copy}</p></article>)}</div>
      </section>
      <section className="parity-landing-section" id="worked-example" ref={worked}>
        <header className="audit-header"><h2>Check the numbers</h2>
          <p>In the 40-row example above, the selection gap is 40% minus 20%. The between-groups ratio is 20% divided by 40%.</p></header>
        <ul className="audit-list">
          <li>Group A has 6 true positives, 2 false positives, 8 true negatives and 4 false negatives.</li>
          <li>Group B has 3 true positives, 1 false positive, 9 true negatives and 7 false negatives.</li>
          <li>The equalized-odds gap is 30 percentage points, precision is 75% in both groups, and accuracy is 65%.</li>
        </ul>
        {showCalculator && <Suspense fallback={<p role="status">Loading the example calculator…</p>}><Calculator /></Suspense>}
      </section>
    </main>
    <Footer />
  </>;
}
