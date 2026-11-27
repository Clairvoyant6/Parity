import { useEffect, useRef, useState } from 'react';
import { Link, NavLink } from 'react-router';
import { Menu, Scale, X } from 'lucide-react';
import { useAnalysis } from '../../context/AnalysisContext';

export function Navbar({ variant = 'marketing' }: { variant?: 'app' | 'marketing' }) {
  const [open, setOpen] = useState(false);
  const [scrolled, setScrolled] = useState(window.scrollY > 20);
  const button = useRef<HTMLButtonElement>(null);
  const { jobId, selectedId, audit } = useAnalysis();
  const marketing = variant === 'marketing';
  const dark = marketing && !scrolled;
  const latest = selectedId ? `/app/analyses/${selectedId}` : '/app/analysis';

  useEffect(() => {
    function onScroll() { setScrolled(window.scrollY > 20); }
    window.addEventListener('scroll', onScroll, { passive: true });
    return () => window.removeEventListener('scroll', onScroll);
  }, []);
  useEffect(() => {
    if (!open) return;
    function onKey(event: KeyboardEvent) {
      if (event.key === 'Escape') { setOpen(false); button.current?.focus(); }
    }
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open]);

  function close() { setOpen(false); button.current?.focus(); }

  function links(mobile = false) {
    const onClick = mobile ? close : undefined;
    return marketing ? <>
      <a href="#how-it-works" onClick={onClick}>How it works</a><a href="#worked-example" onClick={onClick}>Worked example</a>
    </> : <>
      <NavLink to="/app/upload" onClick={onClick}>{jobId ? 'Audit status' : 'Upload'}</NavLink>
      {(selectedId || audit) && <NavLink to={latest} end onClick={onClick}>Current audit</NavLink>}
      <NavLink to="/app/history" onClick={onClick}>Recent audits</NavLink>
    </>;
  }

  return <nav className={`audit-nav ${dark ? 'audit-nav--dark' : ''}`} aria-label="Primary">
    <a className="audit-skip" href="#main-content">Skip to content</a>
    <div className="audit-nav-inner">
      <Link to="/" className="audit-brand" aria-label="Parity home">
        <span><Scale size={18} aria-hidden="true" /></span>Parity
      </Link>
      <div className="audit-nav-links">{links()}</div>
      <Link className="audit-button audit-nav-cta" to="/app/onboard">{marketing ? 'Start an audit' : 'New audit'}</Link>
      <button className="audit-nav-toggle" ref={button} aria-label={open ? 'Close navigation' : 'Open navigation'}
        aria-expanded={open} aria-controls="mobile-navigation" onClick={() => setOpen(value => !value)}>
        {open ? <X aria-hidden="true" /> : <Menu aria-hidden="true" />}
      </button>
    </div>
    <div id="mobile-navigation" hidden={!open} className="audit-nav-mobile">
      {links(true)}<Link to="/app/onboard" className="audit-button" onClick={close}>Start an audit</Link>
    </div>
  </nav>;
}
