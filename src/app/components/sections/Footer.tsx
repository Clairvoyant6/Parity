import { Link } from 'react-router';

export function Footer() {
  return <footer className="parity-footer">
    <div className="parity-footer-inner">
      <div><strong>Parity</strong><p>Local CSV audits for reviewing outcomes, decisions and scores by group.</p></div>
      <nav aria-label="Reading and resources">
        <Link to="/app/onboard">Start an audit</Link>
        <a href="https://fairlearn.org/v0.11/user_guide/assessment/common_fairness_metrics.html">Fairlearn 0.11 · Fairness metric definitions</a>
        <a href="https://www.propublica.org/article/how-we-analyzed-the-compas-recidivism-algorithm">ProPublica · COMPAS methodology (2016)</a>
        <a href="https://www.nyc.gov/site/dca/about/automated-employment-decision-tools.page">NYC Department of Consumer and Worker Protection · Local Law 144 (2021)</a>
      </nav>
    </div>
  </footer>;
}
