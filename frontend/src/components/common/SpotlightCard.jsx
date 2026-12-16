import React from 'react';

/**
 * SpotlightCard
 * Zero-overhead Linear-style surface with CSS variable mouse tracking.
 * Avoids React re-renders on mousemove for optimal 60fps performance.
 */
export default function SpotlightCard({
  children,
  className = '',
  spotlightColor = 'rgba(94, 106, 210, 0.15)',
  spotlightSize = 340,
  onClick,
  ...props
}) {
  const handleMouseMove = (e) => {
    const rect = e.currentTarget.getBoundingClientRect();
    e.currentTarget.style.setProperty('--mouse-x', `${e.clientX - rect.left}px`);
    e.currentTarget.style.setProperty('--mouse-y', `${e.clientY - rect.top}px`);
  };

  return (
    <div
      onMouseMove={handleMouseMove}
      onClick={onClick}
      className={`group relative overflow-hidden rounded-2xl bg-gradient-to-b from-white/[0.06] to-white/[0.02] border border-white/[0.06] shadow-card transition-all duration-300 ease-expo-out hover:border-white/[0.12] hover:shadow-card-hover ${className}`}
      {...props}
    >
      {/* 1px top-edge inner highlight */}
      <div className="pointer-events-none absolute inset-x-0 top-0 h-[1px] bg-gradient-to-r from-transparent via-white/20 to-transparent" />

      {/* Interactive cursor-tracking radial spotlight glow (pure CSS variable driven) */}
      <div
        className="pointer-events-none absolute -inset-px opacity-0 group-hover:opacity-100 transition-opacity duration-300 ease-out"
        style={{
          background: `radial-gradient(${spotlightSize}px circle at var(--mouse-x, -999px) var(--mouse-y, -999px), ${spotlightColor}, transparent 70%)`,
        }}
      />

      {/* Content */}
      <div className="relative z-10">{children}</div>
    </div>
  );
}
