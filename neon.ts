import { defineConfig } from "@neon/config/v1";

export default defineConfig({
  // Declare your Neon services here
  auth: true,
  functions: {
    // Database and outbox health for shop admins; authenticated with a Neon Auth JWT.
    status: { name: "RetailOS status", source: "./functions/status/index.ts" },
  },
  buckets: {
    // Product photos, invoice PDFs, logos and campaign images (backend FileStorage -> S3FileStorage).
    // Private: the API streams files to signed-in users.
    uploads: { access: "private" },
  },
  // Branch policy: per-branch tuning
  branch: (branch) => {
    if (branch.isDefault) {
      // Default branch: no overrides, uses project defaults
      return {};
    }
    if (!branch.exists) {
      // New non-default branches: auto-expire
      // Run `neon checkout <name>` to create a new branch with these settings
      return { ttl: "7d" };
    }
    // Existing branch: no changes
    return {};
  },
});
