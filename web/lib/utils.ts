import { createCn } from "cn/config"

/**
 * `cn` that knows the type roles in app/globals.css: text-meta and text-ui are
 * font sizes, so they merge with text-sm and never knock out a text colour.
 */
export const cn = createCn({
  extend: { classGroups: { "font-size": [{ text: ["meta", "ui"] }] } },
})
