import { useEffect, useRef, useState } from "react";
import {
  Alert,
  Anchor,
  Button,
  Card,
  Checkbox,
  Container,
  Divider,
  FileInput,
  Group,
  Loader,
  NumberInput,
  Paper,
  Progress,
  SimpleGrid,
  Stack,
  Text,
  TextInput,
  ThemeIcon,
  Title,
} from "@mantine/core";
import {
  IconAdjustments,
  IconAlertTriangle,
  IconArrowUpRight,
  IconChartHistogram,
  IconCircleCheck,
  IconFileUpload,
  IconFlask,
  IconFolderOpen,
  IconInfoCircle,
  IconLicense,
  IconPlayerPlay,
  IconUpload,
} from "@tabler/icons-react";

import type { TCoaRseSettings } from "../types";

/** Mirrors the defaults of the block variables, so an untouched page saves
 *  exactly what the block would have used on its own. */
const DEFAULTS: TCoaRseSettings = {
  af3_dir: "",
  chain_map: "D:E:C:A:B",
  energy_threshold: 7,
  io_workers: 8,
  chunk_size: 5000,
  pydock_modules: "bindEy",
  models: "str,seq,bi",
  quality: false,
  quality_metric: "ipsae_d0chn",
  similarity: false,
  consensus: false,
  model: "",
  str_model: "",
  seq_model: "",
  bi_model: "",
  potential: "",
  embeddings_h5: "",
  outdir: "final_results",
  results_dir: "results",
  clean_results: false,
  open_results: true,
  accepted_non_commercial: false,
  accepted_af3_terms: false,
  af3_source: "",
};

/** The predictors, in the order --models lists them. */
const MODEL_ORDER = ["str", "seq", "bi"];

/** Largest archive the upload endpoint accepts (MAX_ARCHIVE_BYTES there). */
const MAX_ARCHIVE_BYTES = 3 * 1024 ** 3;

/** Bytes as the closest readable unit, e.g. "412.3 MB". */
function canSetThreshold(settings: TCoaRseSettings) {
  const models = settings.models.split(",").map((name) => name.trim());
  const structure = models.includes("str");
  const bimodal = models.includes("bi");
  return Boolean(
    settings.potential.trim() &&
      (structure || bimodal) &&
      (!structure || settings.str_model.trim()) &&
      (!bimodal || settings.bi_model.trim()),
  );
}

function formatBytes(bytes: number): string {
  const units = ["B", "kB", "MB", "GB"];
  let value = bytes;
  let unit = 0;

  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }

  return `${value.toFixed(value < 10 && unit > 0 ? 1 : 0)} ${units[unit]}`;
}

export function SetupTCoaRseMain() {
  const [settings, setSettings] = useState<TCoaRseSettings>(DEFAULTS);
  const [saved, setSaved] = useState(false);
  const [archive, setArchive] = useState<File | null>(null);
  const [phase, setPhase] = useState<"idle" | "uploading" | "extracting">(
    "idle",
  );
  const [sent, setSent] = useState(0);
  const uploadRequest = useRef<XMLHttpRequest | null>(null);
  const [exampleSet, setExampleSet] = useState<{
    af3_dir: string;
    folders: number;
  } | null>(null);

  // The example set ships with the TCoaRse checkout of the machine running
  // Horus, so it only exists where the plugin is set up with one (perry). Ask
  // the server, and only offer it when it is there.
  useEffect(() => {
    fetch("tcoarse_api/example_set/")
      .then((response) => response.json())
      .then((data) => {
        if (data?.available && data.af3_dir) {
          setExampleSet({ af3_dir: data.af3_dir, folders: data.folders });
        }
      })
      .catch(() => setExampleSet(null));
  }, []);

  // The AF3 folder is used in place by whichever machine runs the job, and the
  // example set is on the machine running Horus, so it only works for runs on
  // Local. The canvas hands the block to this page along with the variable.
  const selectedRemote: string | undefined =
    window.horusVariable?.getVariable?.()?.block?.selectedRemote;
  const local = selectedRemote === "Local";
  const exampleOffered = Boolean(exampleSet) && local;
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [assetError, setAssetError] = useState<string | null>(null);
  const [storing, setStoring] = useState<string | null>(null);
  const [uploadInfo, setUploadInfo] = useState<string | null>(null);

  // On first open, load whatever the block already holds
  useEffect(() => {
    const variable = window?.horusVariable?.getVariable?.();

    if (variable?.value) {
      const saved = { ...DEFAULTS, ...variable.value } as TCoaRseSettings;

      // The structure classifier used to be saved as `model`. Carry an older
      // page's value over, so a flow saved before the rename still applies it.
      if (!("str_model" in variable.value) && saved.model) {
        saved.str_model = saved.model;
      }
      saved.model = "";

      setSettings(saved);
    }
  }, []);

  // Push every edit back to the block
  useEffect(() => {
    window?.horusVariable?.setVariable?.(settings);
  }, [settings]);

  const update = <K extends keyof TCoaRseSettings>(
    key: K,
    value: TCoaRseSettings[K],
  ) => setSettings((current) => ({ ...current, [key]: value }));

  const setAf3Dir = (
    af3_dir: string,
    af3_source: TCoaRseSettings["af3_source"] = "",
  ) => setSettings((current) => ({ ...current, af3_dir, af3_source }));

  /**
   * Pick the folder with the native explorer of Horus.
   *
   * The page is served from the Horus server, so it is same-origin with the
   * window hosting it and can call its API; the iframe itself only gets
   * `horusVariable` injected.
   */
  const browseFolder = async () => {
    const picked = await parent?.horus?.openExtensionFilePicker?.({
      openFolder: true,
    });

    if (picked) {
      setAf3Dir(picked, "browse");
      setUploadInfo(null);
      setUploadError(null);
    }
  };

  /** Point the pipeline at the example set shipped with TCoaRse. */
  const loadExampleSet = () => {
    if (!exampleSet || !exampleOffered) {
      return;
    }

    setSettings((current) => ({
      ...current,
      af3_dir: exampleSet.af3_dir,
      af3_source: "example",
    }));
    setArchive(null);
    setUploadError(null);
    setUploadInfo(`Using the example set (${exampleSet.folders} TCRs)`);
  };

  /**
   * Send the archive to the page endpoint, which extracts it into the flow
   * folder and answers with the folder the pipeline should run on.
   *
   * XMLHttpRequest rather than fetch: fetch cannot report upload progress, and
   * these archives are large enough that a button reading "Uploading..." for
   * several minutes is indistinguishable from a hang. It also gives a usable
   * abort().
   */
  const uploadArchive = () => {
    if (!archive) {
      return;
    }

    // Refused here so a too-large archive is not sent in full only for the
    // server to reject it
    if (archive.size > MAX_ARCHIVE_BYTES) {
      setUploadInfo(null);
      setUploadError(
        `The archive is ${formatBytes(archive.size)}, above the 3 GB limit. ` +
          "Put the predictions on the machine running Horus and browse to the folder instead.",
      );
      return;
    }

    setUploadError(null);
    setUploadInfo(null);
    setSent(0);
    setPhase("uploading");

    const flowPath = parent?.horus?.getFlow?.()?.path;

    const body = new FormData();
    body.append("archive", archive);
    body.append("flow_path", flowPath ?? "");

    const request = new XMLHttpRequest();
    uploadRequest.current = request;

    request.upload.onprogress = (event) => {
      if (event.lengthComputable) {
        setSent(event.loaded);

        // The server only starts extracting once it holds the whole archive,
        // and it cannot report on that over a request that is already sent.
        // So the bar is honest up to here and indeterminate afterwards.
        if (event.loaded >= event.total) {
          setPhase("extracting");
        }
      }
    };

    request.onload = () => {
      uploadRequest.current = null;
      setPhase("idle");

      let data: {
        ok?: boolean;
        msg?: string;
        af3_dir?: string;
        folders?: number;
        sample?: string[];
      };

      try {
        data = JSON.parse(request.responseText);
      } catch {
        setUploadError(`The server answered with ${request.status}`);
        return;
      }

      if (!data.ok) {
        setUploadError(data.msg ?? "The archive could not be extracted");
        return;
      }

      setAf3Dir(data.af3_dir ?? "", "upload");
      setUploadInfo(
        `Extracted ${data.folders} folders${
          data.sample?.length ? ` (${data.sample.join(", ")}...)` : ""
        }`,
      );
    };

    request.onerror = () => {
      uploadRequest.current = null;
      setPhase("idle");
      setUploadError("The upload failed");
    };

    request.onabort = () => {
      uploadRequest.current = null;
      setPhase("idle");
      setUploadError("The upload was cancelled");
    };

    request.open("POST", "tcoarse_api/upload_af3/");
    request.send(body);
  };

  const cancelUpload = () => uploadRequest.current?.abort();

  const models = settings.models
    .split(",")
    .map((name) => name.trim())
    .filter(Boolean);

  const thresholdUnlocked = canSetThreshold(settings);
  const setOverride = (
    key: "models" | "str_model" | "bi_model" | "potential",
    value: string,
  ) =>
    setSettings((current) => {
      const next = { ...current, [key]: value };
      return canSetThreshold(next)
        ? next
        : { ...next, energy_threshold: DEFAULTS.energy_threshold };
    });

  const setModels = (chosen: string[]) =>
    setOverride(
      "models",
      MODEL_ORDER.filter((name) => chosen.includes(name)).join(","),
    );

  /**
   * Store a classifier or a potentials archive next to the flow and point the
   * setting at it. The page cannot reach the machine that runs the jobs, so
   * without this a model of one's own needs a shell.
   */
  const storeAsset = async (
    target: "str_model" | "seq_model" | "bi_model" | "potential",
    file: File,
  ) => {
    setAssetError(null);
    setStoring(target);

    try {
      const body = new FormData();
      body.append("asset", file);
      body.append("flow_path", parent?.horus?.getFlow?.()?.path ?? "");

      // Relative, like the other two calls: the page is served under
      // /plugins/pages/<page id>/, and a leading slash would post to the
      // server root, where the endpoint is not registered (405).
      const response = await fetch("tcoarse_api/store_asset/", {
        method: "POST",
        body,
      });
      const data: { ok?: boolean; msg?: string; path?: string } =
        await response.json();

      if (!data.ok || !data.path) {
        setAssetError(data.msg ?? "The file could not be stored");
        return;
      }

      if (target === "seq_model") {
        update("seq_model", data.path);
      } else {
        setOverride(target, data.path);
      }
    } catch (error) {
      setAssetError(String(error));
    } finally {
      setStoring(null);
    }
  };

  const localInputOnRemote = !local && Boolean(settings.af3_source);
  const ready =
    settings.af3_dir.trim() && !localInputOnRemote && models.length > 0;
  const busy = phase !== "idle";
  const percent = archive && archive.size ? (sent / archive.size) * 100 : 0;

  if (saved) {
    return (
      <ConfigurationSaved
        accepted={{
          nonCommercial: settings.accepted_non_commercial,
          af3Terms: settings.accepted_af3_terms,
        }}
        setAccepted={(value) =>
          setSettings((current) => ({
            ...current,
            accepted_non_commercial: value.nonCommercial,
            accepted_af3_terms: value.af3Terms,
          }))
        }
      />
    );
  }

  return (
    <Container my="lg">
      <Stack gap="lg">
        <Stack gap="xs" align="center">
          <Title order={2} ta="center">
            <Text
              inherit
              component="span"
              variant="gradient"
              gradient={{ from: "purple", to: "yellow" }}
            >
              TCoaRse
            </Text>
          </Title>
          <Text size="sm" c="dimmed" ta="center" maw={520}>
            Scores TCR-pMHC models from a folder of predicted structures, in one
            job that keeps its intermediates.
          </Text>
        </Stack>

        <Paper withBorder radius="md" p="md" bg="var(--mantine-color-gray-0)">
          <Group gap="xs" wrap="nowrap">
            <IconInfoCircle size={16} />
            <Text size="sm">
              Which steps run follows the models and the analyses chosen below.
              The pipeline itself is documented in the{" "}
              <Anchor
                href="https://github.com/Alexasparis/TCoaRse"
                target="_blank"
                rel="noreferrer"
              >
                TCoaRse repository
              </Anchor>
              .
            </Text>
          </Group>
        </Paper>

        <Card withBorder radius="md" padding="md">
          <Group gap="xs" mb="md">
            <ThemeIcon variant="light" size="sm">
              <IconFolderOpen size={14} />
            </ThemeIcon>
            <Text fw={600}>Input</Text>
          </Group>

          <Stack gap="xs">
            <Group align="flex-end" gap="xs" wrap="nowrap">
              <TextInput
                required
                style={{ flex: 1 }}
                label="AF3 outputs folder"
                description="Folder holding the AlphaFold3 predictions, one subfolder per TCR."
                placeholder="/path/to/af3_outputs"
                value={settings.af3_dir}
                onChange={(event) => setAf3Dir(event.currentTarget.value)}
              />
              <Button
                variant="default"
                leftSection={<IconFolderOpen size={16} />}
                disabled={!local}
                onClick={browseFolder}
              >
                Browse...
              </Button>
              {exampleOffered && exampleSet && (
                <Button
                  variant="light"
                  leftSection={<IconFlask size={16} />}
                  onClick={loadExampleSet}
                  disabled={busy}
                >
                  Load example set
                </Button>
              )}
            </Group>

            <Text size="xs" c="dimmed">
              {local
                ? "Browse for a folder on the Horus server or upload an archive."
                : "Enter the AF3 folder path on the selected remote. Browse and AF3 archive uploads are available on Local only."}
              {exampleOffered &&
                exampleSet &&
                ` Load example set uses the ${exampleSet.folders} TCRs shipped with TCoaRse on this server.`}
              {localInputOnRemote && " Replace the local input before running."}
            </Text>

            <Group align="flex-end" gap="xs" wrap="nowrap">
              <FileInput
                style={{ flex: 1 }}
                label="Or upload an archive"
                description="A .tar, .tar.gz, .tgz or .zip of the AF3 outputs folder, up to 3 GB (3.5 GB once unpacked)."
                placeholder="Choose an archive..."
                accept=".tar,.tar.gz,.tgz,.tar.bz2,.tar.xz,.zip"
                value={archive}
                onChange={setArchive}
                disabled={!local || busy}
              />
              <Button
                leftSection={
                  busy ? <Loader size={16} /> : <IconUpload size={16} />
                }
                disabled={!local || !archive || busy}
                onClick={uploadArchive}
              >
                {busy ? "Working..." : "Upload"}
              </Button>
              {busy && (
                <Button variant="default" color="red" onClick={cancelUpload}>
                  Cancel
                </Button>
              )}
            </Group>

            {busy && (
              <Stack gap={4}>
                <Progress
                  value={phase === "uploading" ? percent : 100}
                  animated={phase === "extracting"}
                  striped={phase === "extracting"}
                />
                <Group justify="space-between">
                  <Text size="xs" c="dimmed">
                    {phase === "uploading"
                      ? `Uploading... ${percent.toFixed(0)}%`
                      : "Extracting on the server..."}
                  </Text>
                  {phase === "uploading" && archive && (
                    <Text size="xs" c="dimmed">
                      {formatBytes(sent)} / {formatBytes(archive.size)}
                    </Text>
                  )}
                </Group>
              </Stack>
            )}

            {uploadError && (
              <Alert
                icon={<IconAlertTriangle />}
                color="red"
                variant="light"
                withCloseButton
                onClose={() => setUploadError(null)}
              >
                {uploadError}
              </Alert>
            )}

            {uploadInfo && (
              <Alert icon={<IconCircleCheck />} color="green" variant="light">
                {uploadInfo}
              </Alert>
            )}
          </Stack>
        </Card>

        <Card withBorder radius="md" padding="md">
          <Group gap="xs" mb="md">
            <ThemeIcon variant="light" size="sm" color="grape">
              <IconAdjustments size={14} />
            </ThemeIcon>
            <Text fw={600}>Parameters</Text>
          </Group>

          <Stack gap="md">
            <Checkbox.Group
              label="Models"
              description="Which predictors to run. The bimodal one reads the energetic features and the embeddings together."
              value={models}
              onChange={setModels}
            >
              <Group mt="xs" gap="lg">
                <Checkbox value="str" label="Structure" />
                <Checkbox value="seq" label="Sequence" />
                <Checkbox value="bi" label="Bimodal" />
              </Group>
            </Checkbox.Group>

            {models.length === 0 && (
              <Alert
                color="orange"
                variant="light"
                icon={<IconAlertTriangle size={16} />}
              >
                Choose at least one model, or the run has nothing to predict
                with.
              </Alert>
            )}

            <TextInput
              label="Chain map"
              description="TCRa:TCRb:peptide:MHC:B2M, as both the contact maps and the energetic scorer read it."
              value={settings.chain_map}
              onChange={(event) =>
                update("chain_map", event.currentTarget.value)
              }
            />
          </Stack>
        </Card>

        <Card withBorder radius="md" padding="md">
          <Group gap="xs" mb="md">
            <ThemeIcon variant="light" size="sm" color="teal">
              <IconChartHistogram size={14} />
            </ThemeIcon>
            <Text fw={600}>Analyses</Text>
          </Group>

          <Stack gap="md">
            <Checkbox
              label="Structural quality assessment"
              description="pDockQ, pDockQ2, ipSAE and the PAE metrics, then a quality tier per model. Needs the AlphaFold confidence files, so it cannot run on a folder of PDB files."
              checked={settings.quality}
              onChange={(event) =>
                update("quality", event.currentTarget.checked)
              }
            />

            {settings.quality && (
              <TextInput
                ml="xl"
                label="Quality metric"
                description="The column each TCR's score is combined with, taking its best model."
                value={settings.quality_metric}
                onChange={(event) =>
                  update("quality_metric", event.currentTarget.value)
                }
              />
            )}

            <Checkbox
              label="Similarity to the training complexes"
              description="TCRdist, Smith-Waterman and Levenshtein in sequence, DockQ in structure."
              checked={settings.similarity}
              onChange={(event) =>
                update("similarity", event.currentTarget.checked)
              }
            />

            <Checkbox
              label="Replica consensus"
              description="Pairwise DockQ between the models of each TCR, to see how much the replicas agree."
              checked={settings.consensus}
              onChange={(event) =>
                update("consensus", event.currentTarget.checked)
              }
            />
          </Stack>
        </Card>

        <Card withBorder radius="md" padding="md">
          <Group gap="xs" mb="md">
            <ThemeIcon variant="light" size="sm" color="grape">
              <IconFileUpload size={14} />
            </ThemeIcon>
            <Text fw={600}>Your own models</Text>
          </Group>

          <Stack gap="md">
            <Text size="xs" c="dimmed">
              Each of these overrides what the installation is configured with,
              for this run only. Leave a field empty to use the shipped default.
              Uploaded classifiers and potentials travel with the job. Enter
              manual paths as they appear on the machine running the job.
            </Text>

            <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
              <div>
                <TextInput
                  label="Structure classifier"
                  placeholder="Optional"
                  value={settings.str_model}
                  onChange={(event) =>
                    setOverride("str_model", event.currentTarget.value)
                  }
                />
                <FileInput
                  size="xs"
                  mt={4}
                  clearable
                  accept=".json"
                  placeholder={
                    storing === "str_model" ? "Storing..." : "or upload a file"
                  }
                  disabled={storing !== null}
                  leftSection={<IconUpload size={12} />}
                  onChange={(file) => file && storeAsset("str_model", file)}
                />
              </div>

              <div>
                <TextInput
                  label="Sequence classifier"
                  placeholder="Optional"
                  value={settings.seq_model}
                  onChange={(event) =>
                    update("seq_model", event.currentTarget.value)
                  }
                />
                <FileInput
                  size="xs"
                  mt={4}
                  clearable
                  accept=".json"
                  placeholder={
                    storing === "seq_model" ? "Storing..." : "or upload a file"
                  }
                  disabled={storing !== null}
                  leftSection={<IconUpload size={12} />}
                  onChange={(file) => file && storeAsset("seq_model", file)}
                />
              </div>

              <div>
                <TextInput
                  label="Bimodal classifier"
                  placeholder="Optional"
                  value={settings.bi_model}
                  onChange={(event) =>
                    setOverride("bi_model", event.currentTarget.value)
                  }
                />
                <FileInput
                  size="xs"
                  mt={4}
                  clearable
                  accept=".json"
                  placeholder={
                    storing === "bi_model" ? "Storing..." : "or upload a file"
                  }
                  disabled={storing !== null}
                  leftSection={<IconUpload size={12} />}
                  onChange={(file) => file && storeAsset("bi_model", file)}
                />
              </div>

              <div>
                <TextInput
                  label="Statistical potentials"
                  description="Folder, e.g. pot_7"
                  placeholder="Optional"
                  value={settings.potential}
                  onChange={(event) =>
                    setOverride("potential", event.currentTarget.value)
                  }
                />
                <FileInput
                  size="xs"
                  mt={4}
                  clearable
                  accept=".zip,.tar,.tar.gz,.tgz"
                  placeholder={
                    storing === "potential" ? "Storing..." : "or upload a file"
                  }
                  disabled={storing !== null}
                  leftSection={<IconUpload size={12} />}
                  onChange={(file) => file && storeAsset("potential", file)}
                />
              </div>
            </SimpleGrid>

            {assetError && (
              <Alert
                color="red"
                variant="light"
                icon={<IconAlertTriangle size={16} />}
                onClose={() => setAssetError(null)}
                withCloseButton
              >
                {assetError}
              </Alert>
            )}

            <TextInput
              label="Embeddings"
              description="Computed earlier. Supplying them skips the ESMC step, the only one that wants a GPU."
              placeholder="Optional"
              value={settings.embeddings_h5}
              onChange={(event) =>
                update("embeddings_h5", event.currentTarget.value)
              }
            />

            <NumberInput
              label="Contact threshold"
              description={
                thresholdUnlocked
                  ? "Distance threshold of the energetic scorer, in angstrom. Match it to the potentials you supplied."
                  : `Fixed at ${DEFAULTS.energy_threshold} A. The potentials are fitted at one threshold and named after it, so supply potentials and a matching classifier for every selected structure or bimodal predictor.`
              }
              min={1}
              disabled={!thresholdUnlocked}
              value={settings.energy_threshold}
              onChange={(value) =>
                update(
                  "energy_threshold",
                  Number(value) || DEFAULTS.energy_threshold,
                )
              }
            />
          </Stack>
        </Card>

        <Card withBorder radius="md" padding="md">
          <Group gap="xs" mb="md">
            <ThemeIcon variant="light" size="sm" color="blue">
              <IconFolderOpen size={14} />
            </ThemeIcon>
            <Text fw={600}>Results</Text>
          </Group>

          <Stack gap="md">
            <SimpleGrid cols={{ base: 1, sm: 2 }} spacing="md">
              <TextInput
                label="Deliverables folder"
                description="The predictions and one CSV per analysis."
                value={settings.outdir}
                onChange={(event) =>
                  update("outdir", event.currentTarget.value)
                }
              />
              <TextInput
                label="Intermediates folder"
                description="Use separate relative folders inside the run folder. Use letters, digits, dots, underscores or hyphens."
                value={settings.results_dir}
                onChange={(event) =>
                  update("results_dir", event.currentTarget.value)
                }
              />
            </SimpleGrid>

            <Checkbox
              label="Delete the intermediates when the run finishes"
              description="Only once the deliverables are written, and never on a failed step, which is when they are worth reading."
              checked={settings.clean_results}
              onChange={(event) =>
                update("clean_results", event.currentTarget.checked)
              }
            />

            <Checkbox
              label="Open the predictions table when the run finishes"
              checked={settings.open_results}
              onChange={(event) =>
                update("open_results", event.currentTarget.checked)
              }
            />
          </Stack>
        </Card>

        <Divider />

        <Group justify="space-between" align="center">
          <Text size="xs" c="dimmed">
            {!models.length
              ? "Select at least one predictor."
              : ready
                ? "Ready to run."
                : "Set the AF3 folder for this machine."}
          </Text>
          <Button
            size="md"
            leftSection={<IconPlayerPlay size={16} />}
            disabled={!ready || busy || storing !== null}
            onClick={() => setSaved(true)}
          >
            Save configuration
          </Button>
        </Group>
      </Stack>
    </Container>
  );
}

/**
 * The screen shown once the configuration is saved.
 *
 * Running is gated behind two explicit confirmations rather than one generic
 * "I accept the terms": the AlphaFold3 output terms restrict commercial use,
 * so the user states that neither they nor their organisation is a commercial
 * entity, and separately that their use of the AF3 output complies with the
 * applicable terms. The wording also keeps TCoaRse described as what it is --
 * a tool that scores structures that already exist, not one that predicts
 * them -- since that distinction is what puts it outside the restriction on
 * AlphaFold3-like structure prediction.
 */
function ConfigurationSaved({
  accepted,
  setAccepted,
}: {
  accepted: { nonCommercial: boolean; af3Terms: boolean };
  setAccepted: (value: { nonCommercial: boolean; af3Terms: boolean }) => void;
}) {
  const canRun = accepted.nonCommercial && accepted.af3Terms;

  return (
    <Container my="lg">
      <Stack align="center" gap="lg" mt="xl">
        <ThemeIcon size={72} radius="xl" variant="light" color="green">
          <IconCircleCheck size={44} />
        </ThemeIcon>
        <Stack gap={4} align="center">
          <Title order={3} ta="center">
            Configuration saved
          </Title>
          <Text size="sm" c="dimmed" ta="center">
            The TCoaRse pipeline is ready to run.
          </Text>
        </Stack>

        <Card withBorder radius="md" padding="md" w="100%">
          <Group gap="xs" mb="sm">
            <ThemeIcon variant="light" size="sm" color="orange">
              <IconLicense size={14} />
            </ThemeIcon>
            <Text fw={600}>Terms of use</Text>
          </Group>

          <Text size="sm" c="dimmed" mb="md">
            TCoaRse evaluates and scores TCR-pMHC structures that already exist.
            It does not predict or generate structures. Its input is the output
            of AlphaFold3, whose terms restrict how that output may be used, so
            please confirm both points below before running.
          </Text>

          <Stack gap="sm">
            <Checkbox
              checked={accepted.nonCommercial}
              onChange={(event) =>
                setAccepted({
                  ...accepted,
                  nonCommercial: event.currentTarget.checked,
                })
              }
              label={
                <Text size="sm">
                  I confirm that neither I nor my organisation is a commercial
                  entity, and that this analysis is not carried out for
                  commercial purposes.
                </Text>
              }
            />
            <Checkbox
              checked={accepted.af3Terms}
              onChange={(event) =>
                setAccepted({
                  ...accepted,
                  af3Terms: event.currentTarget.checked,
                })
              }
              label={
                <Text size="sm">
                  I confirm that my use of the AlphaFold3 output supplied to
                  this pipeline complies with the terms applicable to it.
                </Text>
              }
            />
          </Stack>
        </Card>

        <Button
          rightSection={<IconArrowUpRight size={16} />}
          disabled={!canRun}
          onClick={async () => {
            const placedID =
              await window.horusVariable?.getVariable()?.placedID;

            if (placedID) {
              parent.horus.executeFlow({ placedID });
              parent.horus.closeTab();
            }
          }}
        >
          Execute pipeline & close setup
        </Button>

        {!canRun && (
          <Text size="xs" c="dimmed" ta="center">
            Confirm both statements above to run the pipeline.
          </Text>
        )}
      </Stack>
    </Container>
  );
}
