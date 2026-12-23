import "@fontsource-variable/inter";
import "@fontsource-variable/jetbrains-mono";
import { MotionConfig } from "motion/react";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";

import { SharedTooltipProvider } from "./components/ui/SharedTooltipProvider";
import { App } from "./App";
import "./styles/app.css";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <MotionConfig reducedMotion="user">
      <SharedTooltipProvider><App /></SharedTooltipProvider>
    </MotionConfig>
  </StrictMode>
);
