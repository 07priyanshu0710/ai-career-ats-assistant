import React from 'react';

/**
 * AmbientBackground
 * Lightweight ambient lighting system with top radial glow,
 * ambient accent aura, and subtle technical grid.
 */
export default function AmbientBackground() {
  return (
    <div className="pointer-events-none fixed inset-0 -z-10 overflow-hidden select-none" aria-hidden="true">
      {/* Base Dark Space Gradient */}
      <div className="absolute inset-0 bg-[radial-gradient(ellipse_80%_80%_at_50%_-20%,#0e0e1a_0%,#050506_55%,#020203_100%)]" />

      {/* Top Ambient Glow Blob */}
      <div className="absolute -top-40 left-1/2 -translate-x-1/2 w-[800px] h-[500px] rounded-full bg-[#5E6AD2]/18 blur-[130px] animate-float will-change-transform" />

      {/* Secondary Ambient Aura */}
      <div className="absolute top-[40%] -right-24 w-[500px] h-[500px] rounded-full bg-[#7C3AED]/10 blur-[120px] will-change-transform" />

      {/* 64px Technical Grid Pattern */}
      <div
        className="absolute inset-0 opacity-[0.022]"
        style={{
          backgroundImage: `linear-gradient(to right, #ffffff 1px, transparent 1px), linear-gradient(to bottom, #ffffff 1px, transparent 1px)`,
          backgroundSize: '64px 64px',
        }}
      />
    </div>
  );
}
