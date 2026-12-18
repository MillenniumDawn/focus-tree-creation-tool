// @ts-check
import { defineConfig } from "astro/config";
import starlight from "@astrojs/starlight";

// The app's Help > Documentation link is site + base; a test keeps them equal.
export default defineConfig({
  site: "https://millenniumdawn.github.io",
  base: "/focus-tree-creation-tool",
  integrations: [
    starlight({
      title: "HOI4 Content Maker",
      description:
        "User guide for HOI4 Content Maker, a desktop editor for Hearts of Iron IV focus trees, decisions, events and ideas.",
      social: [
        {
          icon: "github",
          label: "GitHub",
          href: "https://github.com/MillenniumDawn/focus-tree-creation-tool",
        },
      ],
      customCss: ["./src/styles/md-theme.css"],
      // MD's docs use dark code blocks in both color modes.
      expressiveCode: {
        themes: ["github-dark-default"],
        styleOverrides: { borderRadius: "6px" },
      },
      editLink: {
        baseUrl:
          "https://github.com/MillenniumDawn/focus-tree-creation-tool/edit/main/site/",
      },
      sidebar: [
        { label: "Start here", items: [{ autogenerate: { directory: "start" } }] },
        { label: "Guides", items: [{ autogenerate: { directory: "guides" } }] },
        {
          label: "Reference",
          items: [{ autogenerate: { directory: "reference" } }],
        },
      ],
    }),
  ],
});
