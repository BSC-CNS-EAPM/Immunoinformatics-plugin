/**
 * The settings the setup page writes into the block's "Setup TCoaRse"
 * variable. The keys match the ids the block reads in TCoaRsePipeline.py, so
 * anything saved here is picked up as-is; keys left empty fall back to the
 * block variables and then to the TCoaRse configuration.
 *
 * `window.horusVariable` and `window.horus` are already declared globally in
 * src/Setup/components/Setup/types.ts and are not redeclared here.
 */
export type TCoaRseSettings = {
  af3_dir: string;
  chain_map: string;
  energy_threshold: number;
  io_workers: number;
  chunk_size: number;
  pydock_modules: string;

  /** Which predictors to run: any combination of str, seq and bi. */
  models: string;

  /**
   * The optional analyses, all off by default, as in inference.nf. The quality
   * one needs the AlphaFold confidence files, so it cannot run on a folder of
   * PDB files; `quality_metric` is the column its table is combined with.
   */
  quality: boolean;
  quality_metric: string;
  similarity: boolean;
  consensus: boolean;

  /**
   * What this run brings of its own. Anything left empty falls back to the
   * TCoaRse configuration. `model` is the old name of `str_model` and is kept
   * so a page saved before the rename still applies.
   */
  model: string;
  str_model: string;
  seq_model: string;
  bi_model: string;
  potential: string;
  embeddings_h5: string;

  /** Where the run writes, and whether the intermediates are kept. */
  outdir: string;
  results_dir: string;
  clean_results: boolean;
  open_results: boolean;

  /**
   * The terms confirmations, kept with the rest of the settings so the flow
   * records that they were given and for which run.
   */
  accepted_non_commercial: boolean;
  accepted_af3_terms: boolean;

  /**
   * "example" when the AF3 folder is the example set on the machine running
   * Horus. The block refuses to run it on any other remote, where the folder
   * does not exist.
   */
  af3_source: "" | "example";
};

/**
 * `window.horus` and `window.horusVariable` are already declared globally in
 * src/Setup/components/Setup/types.ts, as `any`, and are not redeclared here.
 * Horus injects `horusVariable` into the iframe but not `horus`, so the host
 * API is reached through `parent` -- same-origin, since Horus serves the page.
 */
