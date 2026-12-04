import { useState, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { useNavigate } from 'react-router-dom';
import { Car, ArrowRight } from 'lucide-react';

// Staggered word reveal
function WordReveal({ text, delay = 0, className = '' }: { text: string; delay?: number; className?: string }) {
  const words = text.split(' ');
  return (
    <span className={className}>
      {words.map((word, i) => (
        <span key={i} className="inline-block overflow-hidden mr-[0.25em]">
          <motion.span
            className="inline-block"
            initial={{ y: '110%', opacity: 0 }}
            animate={{ y: 0, opacity: 1 }}
            transition={{
              delay: delay + i * 0.08,
              duration: 0.7,
              ease: [0.215, 0.61, 0.355, 1],
            }}
          >
            {word}
          </motion.span>
        </span>
      ))}
    </span>
  );
}

export function LandingPage() {
  const navigate = useNavigate();
  const introVideoRef = useRef<HTMLVideoElement>(null);
  const [videoProgress, setVideoProgress] = useState(0);
  const [titleFinished, setTitleFinished] = useState(false);

  const handleTimeUpdate = () => {
    if (introVideoRef.current) {
      const { duration, currentTime } = introVideoRef.current;
      if (duration > 0) setVideoProgress((currentTime / duration) * 100);
    }
  };

  const triggerIntroElements = videoProgress >= 38;

  const handleGetStarted = () => {
    navigate('/login/user');
  };

  return (
    <div className="relative w-full min-h-screen min-h-dvh overflow-x-clip overflow-y-auto bg-black font-sans text-white select-none">
      <div className="absolute inset-0">
            {/* Video */}
            <video
              ref={introVideoRef}
              src="/intro.mp4"
              autoPlay
              muted
              playsInline
              preload="metadata"
              onTimeUpdate={handleTimeUpdate}
              className="absolute inset-0 w-full h-full object-cover pointer-events-none"
            />

            {/* Gradient overlays — left-heavy so left content pops */}
            <div className="absolute inset-0 bg-gradient-to-r from-black/75 via-black/30 to-transparent pointer-events-none" />
            <div className="absolute inset-0 bg-gradient-to-t from-black/50 via-transparent to-transparent pointer-events-none" />

            {/* Subtle vignette */}
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: triggerIntroElements ? 0.18 : 0 }}
              transition={{ duration: 2.5 }}
              className="absolute inset-0 bg-black pointer-events-none"
            />

            <div className="relative sm:absolute inset-0 min-h-dvh flex items-center z-10 pointer-events-auto">
              <div className="px-5 py-8 sm:pl-16 lg:pl-24 sm:pr-8 max-w-[600px] w-full">
                <AnimatePresence>
                  {triggerIntroElements && (
                    <>
                      {/* ── Logo row ── */}
                      <motion.div
                        className="flex items-center gap-3 mb-8"
                        initial={{ opacity: 0, x: -30 }}
                        animate={{ opacity: 1, x: 0 }}
                        transition={{ delay: 0.0, duration: 0.7, ease: [0.215, 0.61, 0.355, 1] }}
                      >
                        {/* Icon with glow pulse */}
                        <motion.div
                          initial={{ scale: 0.5, opacity: 0 }}
                          animate={{ scale: 1, opacity: 1 }}
                          transition={{ delay: 0.15, duration: 0.6, ease: [0.34, 1.56, 0.64, 1] }}
                          className="relative"
                        >
                          <motion.div
                            animate={{ opacity: [0.5, 0.15, 0.5], scale: [1, 1.35, 1] }}
                            transition={{ duration: 2.5, repeat: Infinity, ease: 'easeInOut' }}
                            className="absolute inset-0 rounded-xl bg-[var(--brand)] blur-md"
                          />
                          <div className="relative w-10 h-10 rounded-xl bg-gradient-to-br from-[var(--brand)] to-[var(--brand-light)] flex items-center justify-center shadow-lg">
                            <Car className="w-5 h-5 text-white" />
                          </div>
                        </motion.div>

                        <motion.span
                          initial={{ opacity: 0 }}
                          animate={{ opacity: 1 }}
                          transition={{ delay: 0.3, duration: 0.6 }}
                          className="text-sm font-bold tracking-[0.2em] text-white/70 uppercase"
                        >
                          ParkEase AI
                        </motion.span>
                      </motion.div>

                      {/* ── Thin accent line ── */}
                      <motion.div
                        initial={{ scaleX: 0 }}
                        animate={{ scaleX: 1 }}
                        transition={{ delay: 0.35, duration: 0.9, ease: [0.76, 0, 0.24, 1] }}
                        style={{ transformOrigin: 'left' }}
                        className="h-[1.5px] w-20 bg-gradient-to-r from-[var(--brand)] to-transparent mb-7"
                      />

                      {/* ── Main title ── */}
                      <div className="mb-5">
                        <h1 className="font-sora font-extrabold tracking-tight text-white leading-[1.05]"
                            style={{ fontSize: 'clamp(30px, 5.5vw, 80px)' }}>
                          <div className="overflow-hidden">
                            <WordReveal text="Smart Parking," delay={0.4} />
                          </div>
                          <div className="overflow-hidden">
                            <WordReveal
                              text="Reimagined."
                              delay={0.65}
                              className="text-transparent bg-clip-text bg-gradient-to-r from-purple-400 via-indigo-200 to-white"
                            />
                          </div>
                        </h1>
                      </div>

                      {/* ── Subtitle ── */}
                      <motion.p
                        initial={{ opacity: 0, y: 12 }}
                        animate={{ opacity: 1, y: 0 }}
                        transition={{ delay: 1.1, duration: 0.8 }}
                        className="text-sm sm:text-base text-white/60 font-medium leading-relaxed mb-7 max-w-[420px]"
                      >
                        AI-powered Digital Twin visualization for modern parking facilities. Real-time, intelligent, and seamless.
                      </motion.p>

                      {/* ── Feature pills ── */}
                      <motion.div
                        initial={{ opacity: 0 }}
                        animate={{ opacity: 1 }}
                        transition={{ delay: 1.35, duration: 0.6 }}
                        className="flex flex-wrap gap-2 mb-8"
                      >
                        {['Digital Twin', 'AI Prediction', 'Real-time', 'IoT'].map((label, i) => (
                          <motion.span
                            key={label}
                            initial={{ opacity: 0, y: 8 }}
                            animate={{ opacity: 1, y: 0 }}
                            transition={{ delay: 1.45 + i * 0.08 }}
                            className="text-[11px] font-semibold px-3 py-1 rounded-full border border-white/15 bg-white/8 text-white/60 backdrop-blur-sm"
                          >
                            {label}
                          </motion.span>
                        ))}
                      </motion.div>

                      {/* ── CTA ── */}
                      <motion.div
                        initial={{ opacity: 0, y: 14 }}
                        animate={titleFinished ? { opacity: 1, y: 0 } : { opacity: 0, y: 14 }}
                        transition={{ duration: 0.7, ease: [0.16, 1, 0.3, 1] }}
                        onAnimationComplete={() => setTitleFinished(true)}
                      >
                        <motion.button
                          onClick={handleGetStarted}
                          whileHover={{ scale: 1.04 }}
                          whileTap={{ scale: 0.97 }}
                          className="group flex items-center gap-3 px-7 py-3.5 min-h-[44px] rounded-xl text-sm font-bold text-white bg-gradient-to-r from-[var(--brand)] to-[var(--brand-light)] shadow-xl shadow-[var(--brand)]/30 transition-all"
                        >
                          Get Started
                          <motion.span
                            animate={{ x: [0, 5, 0] }}
                            transition={{ duration: 1.6, repeat: Infinity, ease: 'easeInOut' }}
                          >
                            <ArrowRight className="w-4 h-4" />
                          </motion.span>
                        </motion.button>
                      </motion.div>
                    </>
                  )}
                </AnimatePresence>
              </div>
            </div>

            {/* Video progress line at bottom */}
            <div
              className="absolute bottom-0 left-0 right-0 h-[2px] origin-left bg-gradient-to-r from-[var(--brand)] to-[var(--brand-light)] transition-transform duration-300"
              style={{ transform: `scaleX(${Math.max(0, Math.min(1, videoProgress / 100))})` }}
            />
      </div>
    </div>
  );
}
