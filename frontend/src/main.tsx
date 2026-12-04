import React from 'react'
import ReactDOM from 'react-dom/client'
import App from './App.tsx'
import './index.css'
import 'leaflet/dist/leaflet.css';



// Apply saved theme before rendering to prevent FOUC
const savedPref = localStorage.getItem('parkease-theme') || 'system';
let applyDark = false;

if (savedPref === 'dark') {
  applyDark = true;
} else if (savedPref === 'system') {
  applyDark = window.matchMedia('(prefers-color-scheme: dark)').matches;
}
// savedPref === 'light' → applyDark stays false

if (applyDark) {
  document.documentElement.classList.add('dark');
  document.documentElement.setAttribute('data-theme', 'dark');
} else {
  document.documentElement.classList.remove('dark');
  document.documentElement.setAttribute('data-theme', 'light');
}

class ErrorBoundary extends React.Component<{ children: React.ReactNode }, { hasError: boolean, error: any }> {
  constructor(props: { children: React.ReactNode }) {
    super(props);
    this.state = { hasError: false, error: null };
  }

  static getDerivedStateFromError(error: any) {
    return { hasError: true, error };
  }

  render() {
    if (this.state.hasError) {
      return (
        <div style={{ padding: 24, fontFamily: 'system-ui, sans-serif', maxWidth: 480, margin: '48px auto' }}>
          <h1 style={{ fontSize: 20, fontWeight: 700, marginBottom: 8 }}>Something went wrong.</h1>
          <p style={{ fontSize: 14, color: '#4b5563', marginBottom: 16 }}>
            An unexpected error occurred. Please refresh the page to continue.
          </p>
          {import.meta.env.DEV && this.state.error && (
            <pre style={{ fontSize: 12, color: '#b91c1c', overflow: 'auto' }}>{String(this.state.error?.message || this.state.error)}</pre>
          )}
        </div>
      );
    }
    return this.props.children;
  }
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <ErrorBoundary>
      <App />
    </ErrorBoundary>
  </React.StrictMode>,
)
