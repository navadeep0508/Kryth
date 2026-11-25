import { createCliRenderer } from "@opentui/core";
import { createRoot } from "@opentui/react";
import { App } from "./App.tsx";
import { KrythBridgeClient } from "./bridge/client.ts";
import { THEME } from "./theme/monochrome.ts";

function parseCliArgs(argv: string[]): {
  cwd?: string;
  resume?: string;
  upgradeNotice?: string;
  wsUrl?: string;
  token?: string;
} {
  const result: {
    cwd?: string;
    resume?: string;
    upgradeNotice?: string;
    wsUrl?: string;
    token?: string;
  } = {};

  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === "--cwd" && argv[i + 1]) {
      result.cwd = argv[++i];
    } else if (arg === "--resume" && argv[i + 1]) {
      result.resume = argv[++i];
    } else if (arg === "--upgrade-notice" && argv[i + 1]) {
      result.upgradeNotice = argv[++i];
    } else if (arg === "--ws" && argv[i + 1]) {
      result.wsUrl = argv[++i];
    } else if (arg === "--token" && argv[i + 1]) {
      result.token = argv[++i];
    }
  }
  return result;
}

async function main(): Promise<void> {
  const args = parseCliArgs(process.argv.slice(2));

  const client = new KrythBridgeClient({
    cwd: args.cwd || process.env.KRYTH_CWD || process.cwd(),
    resume: args.resume || process.env.KRYTH_RESUME || undefined,
    upgradeNotice: args.upgradeNotice || process.env.KRYTH_UPGRADE_NOTICE || undefined,
    wsUrl: args.wsUrl || process.env.KRYTH_BRIDGE_WS || undefined,
    serviceToken: args.token || process.env.KRYTH_SERVICE_TOKEN || undefined,
  });

  const renderer = await createCliRenderer({
    exitOnCtrlC: false,
    clearOnShutdown: true,
    useMouse: true,
    backgroundColor: THEME.bg,
    screenMode: "alternate-screen",
    onDestroy: () => {
      void client.shutdown().finally(() => {
        process.exit(0);
      });
    },
  });

  const root = createRoot(renderer);
  root.render(<App client={client} />);
  await client.connect();
}

void main();
