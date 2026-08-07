/** @type {import('next').NextConfig} */
const nextConfig = {
  output: "standalone",
  // Empty turbopack config tells Next.js 16 we are intentionally using Turbopack
  // with no custom configuration needed.
  turbopack: {},
};

export default nextConfig;
