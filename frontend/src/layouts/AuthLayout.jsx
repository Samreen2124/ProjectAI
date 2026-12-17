import { Link } from 'react-router-dom'

function AuthLayout({ children }) {
  return (
    <div className="auth-layout">
      <aside className="auth-aside">
        <Link className="brand brand--light" to="/" aria-label="Multi-Agent AI home">
          <span className="brand-mark" aria-hidden="true">M</span>
          <span>Multi-Agent AI</span>
        </Link>

        <div className="auth-aside-copy">
          <p className="aside-kicker">Intelligence, aligned.</p>
          <h2>Make your team&apos;s next move its best one.</h2>
          <p>
            A considered workspace for the people and processes that move your
            business forward.
          </p>
        </div>

        <div className="orbit-art" aria-hidden="true">
          <span className="orbit orbit--one" />
          <span className="orbit orbit--two" />
          <span className="orbit orbit--three" />
          <span className="orbit-core" />
          <span className="orbit-node orbit-node--one" />
          <span className="orbit-node orbit-node--two" />
          <span className="orbit-node orbit-node--three" />
        </div>

        <p className="aside-caption">One platform. Different perspectives. Shared momentum.</p>
      </aside>

      <main className="auth-main">
        <div className="auth-main-top">
          <span className="security-indicator">
            <span className="security-dot" aria-hidden="true" />
            Secure workspace access
          </span>
        </div>
        <section className="auth-card">{children}</section>
        <p className="auth-footnote">Built for thoughtful, connected work.</p>
      </main>
    </div>
  )
}

export default AuthLayout
