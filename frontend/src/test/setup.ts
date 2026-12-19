import "@testing-library/jest-dom/vitest";

import { setLocale } from "@/i18n/core";

// The UI follows the browser language (jsdom says en-US); tests check the Italian texts.
setLocale("it");
