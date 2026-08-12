/** @type {import('jest').Config} */
const config = {
  preset: "ts-jest",
  testEnvironment: "jsdom",
  // Run tests anywhere under the project root
  roots: ["<rootDir>"],
  // Only collect tests from __tests__
  testMatch: ["**/__tests__/**/*.test.ts", "**/__tests__/**/*.test.tsx"],
  // Load polyfills before each test file
  setupFilesAfterEnv: ["<rootDir>/__tests__/setup.ts"],
  moduleNameMapper: {
    // Resolve Next.js @/ path aliases
    "^@/(.*)$": "<rootDir>/$1",
    // Stub out CSS / image imports that Jest can't process
    "\\.(css|less|scss|sass)$": "<rootDir>/__tests__/__mocks__/styleMock.js",
  },
  // Exclude node_modules and .next from scanning
  testPathIgnorePatterns: ["/node_modules/", "/.next/"],
  transform: {
    "^.+\\.tsx?$": [
      "ts-jest",
      {
        tsconfig: {
          jsx: "react",
          esModuleInterop: true,
        },
      },
    ],
  },
  testEnvironmentOptions: {
    customExportConditions: ["node", "require", "default"],
  },
};

module.exports = config;
