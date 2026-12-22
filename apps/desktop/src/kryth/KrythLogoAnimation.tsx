import * as React from "react";
import { motion, useReducedMotion } from "motion/react";

export function KrythLogoAnimation({
  size = "large",
  animate = true,
}: {
  size?: "small" | "medium" | "large";
  animate?: boolean;
}) {
  const reduce = useReducedMotion();
  const dim = size === "small" ? 40 : size === "medium" ? 88 : 132;
  const shouldAnimate = animate && !reduce;

  if (!shouldAnimate) {
    return (
      <img
        src="/kryth-logo.png"
        alt="KRYTH"
        width={dim}
        height={dim}
        draggable={false}
        className="select-none object-contain"
        style={{ width: dim, height: dim }}
      />
    );
  }

  return (
    <motion.div
      initial={{ opacity: 0, scale: 0.9, y: 8, filter: "blur(8px)" }}
      animate={{ opacity: 1, scale: 1, y: 0, filter: "blur(0px)" }}
      transition={{ duration: 0.65, ease: [0.22, 1, 0.36, 1] }}
      style={{ width: dim, height: dim }}
      className="relative flex shrink-0 items-center justify-center"
    >
      {/* Soft accent halo behind the emblem. */}
      <motion.span
        aria-hidden="true"
        initial={{ opacity: 0, scale: 0.7 }}
        animate={{ opacity: [0, 0.55, 0.32], scale: [0.7, 1.05, 1] }}
        transition={{ duration: 1.4, ease: "easeOut" }}
        className="pointer-events-none absolute inset-[-18%] rounded-full"
        style={{
          background:
            "radial-gradient(circle, rgba(22,93,255,0.22) 0%, rgba(22,93,255,0.08) 45%, transparent 70%)",
          filter: "blur(6px)",
        }}
      />
      <img
        src="/kryth-logo.png"
        alt="KRYTH"
        draggable={false}
        className="relative h-full w-full select-none object-contain"
      />
      {/* Shine sweep masked to the logo silhouette so only the emblem glints. */}
      <span
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 overflow-hidden"
        style={{
          WebkitMaskImage: "url('/kryth-logo.png')",
          maskImage: "url('/kryth-logo.png')",
          WebkitMaskSize: "contain",
          maskSize: "contain",
          WebkitMaskRepeat: "no-repeat",
          maskRepeat: "no-repeat",
          WebkitMaskPosition: "center",
          maskPosition: "center",
        }}
      >
        <motion.span
          initial={{ x: "-140%" }}
          animate={{ x: "360%" }}
          transition={{
            delay: 0.55,
            duration: 1.1,
            ease: "easeInOut",
            repeat: Infinity,
            repeatDelay: 4.2,
          }}
          className="absolute inset-y-0 left-0 w-1/2"
          style={{
            background:
              "linear-gradient(105deg, transparent 0%, rgba(255,255,255,0.18) 35%, rgba(255,255,255,0.9) 50%, rgba(255,255,255,0.18) 65%, transparent 100%)",
            filter: "blur(1px)",
          }}
        />
      </span>
    </motion.div>
  );
}
