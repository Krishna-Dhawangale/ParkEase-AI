import { useEffect, useRef, useState } from 'react';
import Lenis from 'lenis';
import { useLocation } from 'react-router-dom';

interface LenisProviderProps {
  children: React.ReactNode;
}

export function LenisProvider({ children }: LenisProviderProps) {
  const lenisRef = useRef<Lenis | null>(null);
  const location = useLocation();
  const [isEnabled, setIsEnabled] = useState(true);

  // We disable Lenis entirely on digital twin canvas since it handles its own 3D scene controls
  useEffect(() => {
    const mediaQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
    const updateEnabled = () => {
      const isDigitalTwinRoute = location.pathname.includes('digital-twin');
      setIsEnabled(!isDigitalTwinRoute && !mediaQuery.matches);
    };
    updateEnabled();
    mediaQuery.addEventListener?.('change', updateEnabled);
    return () => {
      mediaQuery.removeEventListener?.('change', updateEnabled);
    };
  }, [location.pathname]);

  useEffect(() => {
    if (!isEnabled) {
      if (lenisRef.current) {
        lenisRef.current.destroy();
        lenisRef.current = null;
      }
      return;
    }

    const lenis = new Lenis({
      duration: 1.2,
      easing: (t) => Math.min(1, 1.001 - Math.pow(2, -10 * t)),
      orientation: 'vertical',
      gestureOrientation: 'vertical',
      smoothWheel: true,
      wheelMultiplier: 1,
      touchMultiplier: 2,
    });

    lenisRef.current = lenis;
    let disposed = false;
    let rafId = 0;

    function raf(time: number) {
      if (disposed) return;
      lenis.raf(time);
      rafId = requestAnimationFrame(raf);
    }

    rafId = requestAnimationFrame(raf);

    return () => {
      disposed = true;
      cancelAnimationFrame(rafId);
      lenis.destroy();
      lenisRef.current = null;
    };
  }, [isEnabled]);

  // Ensure scroll top on route change if enabled
  useEffect(() => {
    if (isEnabled && lenisRef.current) {
      lenisRef.current.scrollTo(0, { immediate: true });
    }
  }, [location.pathname, isEnabled]);

  return <>{children}</>;
}
