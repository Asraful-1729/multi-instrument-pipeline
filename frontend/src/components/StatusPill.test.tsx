import { render, screen } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import { StatusPill } from './StatusPill';

describe('StatusPill', () => {
  it('renders a known status with its label and status-specific class', () => {
    render(<StatusPill status="success" />);
    const pill = screen.getByText('Success');
    expect(pill).toHaveClass('status-pill--success');
  });

  it('renders failed and running with their own classes', () => {
    const { rerender } = render(<StatusPill status="failed" />);
    expect(screen.getByText('Failed')).toHaveClass('status-pill--failed');

    rerender(<StatusPill status="running" />);
    expect(screen.getByText('Running')).toHaveClass('status-pill--running');
  });

  it('falls back to the raw value for an unknown status, without a status class', () => {
    render(<StatusPill status="mystery" />);
    const pill = screen.getByText('mystery');
    expect(pill.className).toBe('status-pill');
  });
});
