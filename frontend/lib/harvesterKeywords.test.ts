import { describe, expect, it } from "vitest";

import {
  ALL_HARVEST_KEYWORDS,
  HARVEST_KEYWORD_CATEGORIES,
  countKeywords,
  hasKeyword,
  splitKeywords,
  toggleKeyword,
  type HarvestKeywordCategoryId,
} from "./harvesterKeywords";

describe("taksonomi kata kunci harvester", () => {
  it("memuat ketujuh kategori dengan ID dan kata kunci yang dipersyaratkan", () => {
    const ids = HARVEST_KEYWORD_CATEGORIES.map((category) => category.id);
    expect(ids).toEqual([
      "layout",
      "structure",
      "style",
      "industry",
      "lighting",
      "materials",
      "framing",
    ] satisfies HarvestKeywordCategoryId[]);
    for (const category of HARVEST_KEYWORD_CATEGORIES) {
      expect(category.label.trim()).not.toBe("");
      expect(category.keywords.length).toBeGreaterThan(0);
    }
    expect(HARVEST_KEYWORD_CATEGORIES.find((c) => c.id === "layout")?.keywords).toContain(
      "island exhibition booth",
    );
    expect(HARVEST_KEYWORD_CATEGORIES.find((c) => c.id === "style")?.keywords).toContain(
      "minimalist exhibition booth",
    );
    expect(HARVEST_KEYWORD_CATEGORIES.find((c) => c.id === "framing")?.keywords).toContain(
      "front view",
    );
    // Katalog menerima semua sudut kamera, bukan hanya tampak depan.
    expect(HARVEST_KEYWORD_CATEGORIES.find((c) => c.id === "framing")?.keywords).toEqual(
      expect.arrayContaining(["side view", "three-quarter view", "angled corner view"]),
    );
  });

  it("seluruh kata kunci unik dan tidak memiliki duplikat lintas kategori", () => {
    const lower = ALL_HARVEST_KEYWORDS.map((keyword) => keyword.toLowerCase());
    expect(new Set(lower).size).toBe(lower.length);
  });
});

describe("splitKeywords", () => {
  it("memecah pada koma, baris baru, dan titik koma lalu membersihkan spasi", () => {
    expect(splitKeywords("a, b\nc ; d , , ")).toEqual(["a", "b", "c", "d"]);
    expect(splitKeywords("")).toEqual([]);
  });
});

describe("hasKeyword", () => {
  it("mencocokkan tanpa memperhatikan kapital", () => {
    expect(hasKeyword("Exhibition BOOTH, other", "exhibition booth")).toBe(true);
    expect(hasKeyword("a, b", "c")).toBe(false);
  });
});

describe("toggleKeyword", () => {
  it("menambahkan kata kunci ke textarea kosong tanpa pemisah awal", () => {
    expect(toggleKeyword("", "exhibition booth")).toBe("exhibition booth");
    expect(toggleKeyword("   ", "exhibition booth")).toBe("exhibition booth");
  });

  it("menambahkan ke daftar koma tanpa duplikat koma", () => {
    expect(toggleKeyword("a, b", "c")).toBe("a, b, c");
    expect(toggleKeyword("a, b,", "c")).toBe("a, b, c");
  });

  it("menambahkan ke daftar baris baru dan tetap merapikan pemisah", () => {
    expect(toggleKeyword("a\nb", "c")).toBe("a, b, c");
  });

  it("menghapus kata kunci yang sudah ada (case-insensitive) dan merapikan", () => {
    expect(toggleKeyword("a, b, c", "B")).toBe("a, c");
    expect(toggleKeyword("a\nb\nc", "b")).toBe("a, c");
    expect(toggleKeyword("a, b,", "a")).toBe("b");
  });

  it("mengembalikan nilai yang sama untuk kata kunci kosong", () => {
    expect(toggleKeyword("a, b", "   ")).toBe("a, b");
  });
});

describe("countKeywords", () => {
  it("menghitung tanpa duplikasi case-insensitive", () => {
    expect(countKeywords("a, A, b\nc")).toBe(3);
    expect(countKeywords("")).toBe(0);
  });
});
