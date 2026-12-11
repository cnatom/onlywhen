/** Centralized typed application state and cross-view coordination hooks. */

import type {
  ChannelsConfigResponse,
  HarnessesResponse,
  HostsPayload,
  MarketplacePlugin,
  OutputsResponse,
  OverviewResponse,
  PetMessage,
  PetQuote,
} from "./types";

export type ThemePref = "system" | "light" | "dark";
export type SettingSection = "general" | "pet" | "link";
export type FeedNav = "chat" | "active" | "silent" | "all" | "done";

export interface AppState {
  currentTab: string;
  activeFeedNav: FeedNav;
  activeChannelId: string;
  mountedPluginKey: string;
  activeSettingSection: SettingSection;
  showAddDevicePanel: boolean;
  showAddDeviceAdvanced: boolean;
  addDeviceCmdPlatform: "win" | "unix";
  showSharePanel: boolean;
  generatedShareUri: string;
  editingHostId: string;
  editHostNameDraft: string;
  revealEditHostLink: boolean;
  savedMemorySnapshot: string;

  cachedOverview: OverviewResponse | null;
  cachedHosts: HostsPayload | null;
  cachedOutsData: OutputsResponse | null;
  cachedHarnesses: HarnessesResponse | null;
  cachedPetMode: "silent" | "companion";
  cachedPetVisible: boolean;
  cachedEmailCfg: ChannelsConfigResponse | null;

  petMessages: PetMessage[];
  petThinking: boolean;
  petThinkingSince: number;
  petStreamingText: string;
  pendingReplyQuote: PetQuote | null;
  pendingImages: string[];
  chatStream: EventSource | null;

  marketplaceCache: MarketplacePlugin[] | null;
  marketplaceQuery: string;
  marketplaceCat: string;
  selectedMarketPluginId: string;
  activeEngineId: string;

  /** Monotonically incremented whenever the active device changes to drop stale async work. */
  deviceEpoch: number;
  /** Monotonically incremented on channel detail renders to drop stale async HTML commits. */
  channelRenderGen: number;
  /** Preserved draft for the Add Device form across progressive disclosure toggles. */
  addDeviceDraft: { raw: string; name: string; token: string };
}

export const appState: AppState = {
  currentTab: "feed",
  activeFeedNav: "chat",
  activeChannelId: "",
  mountedPluginKey: "",
  activeSettingSection: "general",
  showAddDevicePanel: false,
  showAddDeviceAdvanced: false,
  addDeviceCmdPlatform: "win",
  showSharePanel: false,
  generatedShareUri: "",
  editingHostId: "",
  editHostNameDraft: "",
  revealEditHostLink: false,
  savedMemorySnapshot: "",

  cachedOverview: null,
  cachedHosts: null,
  cachedOutsData: null,
  cachedHarnesses: null,
  cachedPetMode: "silent",
  cachedPetVisible: true,
  cachedEmailCfg: null,

  petMessages: [],
  petThinking: false,
  petThinkingSince: 0,
  petStreamingText: "",
  pendingReplyQuote: null,
  pendingImages: [],
  chatStream: null,

  marketplaceCache: null,
  marketplaceQuery: "",
  marketplaceCat: "全部",
  selectedMarketPluginId: "",
  activeEngineId: "",

  deviceEpoch: 0,
  channelRenderGen: 0,
  addDeviceDraft: { raw: "", name: "", token: "" },
};

/** Coordinator hooks registered once by main.ts so view modules stay decoupled. */
export interface AppCoordinator {
  loadAll: (force?: boolean) => Promise<void>;
  switchView: (tab: string) => void;
  onPeerOnlineChange: (online: boolean) => void;
}

let _coordinator: AppCoordinator = {
  loadAll: async () => {},
  switchView: () => {},
  onPeerOnlineChange: () => {},
};

export function registerCoordinator(coord: AppCoordinator): void {
  _coordinator = coord;
}

export function reloadAll(force = true): Promise<void> {
  return _coordinator.loadAll(force);
}

export function navigateTab(tab: string): void {
  _coordinator.switchView(tab);
}

export function notifyPeerOnlineChange(online: boolean): void {
  _coordinator.onPeerOnlineChange(online);
}
