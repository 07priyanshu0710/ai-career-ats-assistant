import React from 'react';

export default class ErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { hasError: false };
  }

  static getDerivedStateFromError() {
    return { hasError: true };
  }

  componentDidCatch(error) {
    console.error('Unhandled UI error:', error);
  }

  render() {
    if (this.state.hasError) {
      return (
        <div className="min-h-screen flex items-center justify-center bg-[#08090a] text-white p-6">
          <div className="max-w-md text-center space-y-4 p-8 rounded-2xl border border-white/10 bg-white/[0.03]">
            <h1 className="text-lg font-semibold">Something went wrong</h1>
            <p className="text-xs text-white/60">
              An unexpected error occurred while rendering this view.
            </p>
            <button
              type="button"
              onClick={() => window.location.reload()}
              className="btn-primary text-xs px-4 py-2"
            >
              Reload App
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
