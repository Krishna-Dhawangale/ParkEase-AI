import React, { useEffect, useRef } from 'react';
import { cn } from '../../lib/utils';
import { motion } from 'framer-motion';

interface GlowingCardProps extends React.HTMLAttributes<HTMLDivElement> {
  children: React.ReactNode;
  gradientColor?: string;
  className?: string;
  containerClassName?: string;
}

export function GlowingCard({ 
  children, 
  gradientColor = 'rgba(20, 184, 166, 0.15)', // Brand Teal with low opacity
  className,
  containerClassName,
  ...props 
}: GlowingCardProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const glowRef = useRef<HTMLDivElement>(null);
  const rectRef = useRef<DOMRect | null>(null);
  const rafIdRef = useRef<number>(0);

  useEffect(() => {
    return () => {
      if (rafIdRef.current) cancelAnimationFrame(rafIdRef.current);
    };
  }, []);

  const handleMouseMove = (e: React.MouseEvent<HTMLDivElement>) => {
    if (!containerRef.current || !glowRef.current) return;
    const rect = rectRef.current ?? containerRef.current.getBoundingClientRect();
    rectRef.current = rect;
    const x = e.clientX - rect.left;
    const y = e.clientY - rect.top;
    if (rafIdRef.current) cancelAnimationFrame(rafIdRef.current);
    rafIdRef.current = requestAnimationFrame(() => {
      if (glowRef.current) {
        glowRef.current.style.background = `radial-gradient(400px circle at ${x}px ${y}px, ${gradientColor}, transparent 40%)`;
      }
    });
  };

  const handleMouseEnter = () => {
    if (containerRef.current) {
      rectRef.current = containerRef.current.getBoundingClientRect();
    }
    if (glowRef.current) {
      glowRef.current.style.opacity = '1';
    }
  };

  const handleMouseLeave = () => {
    rectRef.current = null;
    if (glowRef.current) {
      glowRef.current.style.opacity = '0';
    }
  };

  return (
    <motion.div
      ref={containerRef}
      onMouseMove={handleMouseMove}
      onMouseEnter={handleMouseEnter}
      onMouseLeave={handleMouseLeave}
      whileHover={{ y: -2 }}
      transition={{ duration: 0.2, ease: "easeOut" }}
      className={cn(
        "relative rounded-xl border border-gray-200 dark:border-gray-800 bg-white dark:bg-gray-900 overflow-hidden shadow-sm transition-transform",
        containerClassName
      )}
      {...(props as any)}
    >
      <div
        ref={glowRef}
        className="pointer-events-none absolute inset-0 opacity-0 transition-opacity duration-500 ease-in-out"
      />
      <div className={cn("relative z-10", className)}>
        {children}
      </div>
    </motion.div>
  );
}
