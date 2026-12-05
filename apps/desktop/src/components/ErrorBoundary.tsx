import { AlertTriangle, RotateCcw } from "lucide-react";
import { Component, type ErrorInfo, type ReactNode } from "react";

import { Button } from "./ui";

interface ErrorBoundaryProps {
  children: ReactNode;
  fallbackTitle?: string;
}

interface ErrorBoundaryState {
  error: Error | null;
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("[MemCanvas UI ErrorBoundary]", error, info.componentStack);
  }

  render() {
    if (this.state.error) {
      return (
        <div className="flex h-full w-full flex-col items-center justify-center bg-surface-subtle p-6 text-center">
          <div className="max-w-sm rounded-md border border-border-default bg-surface p-5 shadow-sm">
            <div className="mx-auto mb-2.5 flex h-9 w-9 items-center justify-center rounded-md bg-danger-bg text-danger-ink">
              <AlertTriangle size={16} aria-hidden="true" />
            </div>
            <h2 className="m-0 text-sm font-semibold text-ink-primary">
              {this.props.fallbackTitle || "Panel render error"}
            </h2>
            <p className="m-0 mt-1.5 text-xs text-ink-muted break-words leading-relaxed">
              {this.state.error.message}
            </p>
            <div className="mt-4">
              <Button
                variant="primary"
                size="sm"
                onClick={() => this.setState({ error: null })}
              >
                <RotateCcw size={14} aria-hidden="true" />
                Retry
              </Button>
            </div>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
