"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  CalendarHeart,
  Flame,
  Mic,
  Plus,
  Search,
  Sparkles,
} from "lucide-react";
import { CompatibilityDrawer } from "@/components/CompatibilityDrawer";
import { DiscoveryView } from "@/components/DiscoveryView";
import { LiveChatView } from "@/components/LiveChatView";
import { NavigationShell, type NavTab } from "@/components/NavigationShell";
import { PostComposerModal } from "@/components/PostComposerModal";
import { VibeFeedCard } from "@/components/VibeFeedCard";
import { VoiceOnboardingModal } from "@/components/VoiceOnboardingModal";
import { roxaApi } from "@/lib/api";
import type {
  ActiveMode,
  DiscoverCandidate,
  MatchItem,
  Profile,
  VibePost,
} from "@/lib/types";

export default function RoxaAppPage() {
  const [viewerId, setViewerId] = useState<string>("usr_alex");
  const [viewer, setViewer] = useState<Profile | null>(null);
  const [personas, setPersonas] = useState<Profile[]>([]);

  const [mode, setMode] = useState<ActiveMode>("dating");
  const [activeTab, setActiveTab] = useState<NavTab>("discover");

  // Feed state
  const [feedKind, setFeedKind] = useState<string>("all");
  const [feedSearch, setFeedSearch] = useState<string>("");
  const [posts, setPosts] = useState<VibePost[]>([]);
  const [loadingFeed, setLoadingFeed] = useState<boolean>(true);
  const [apiError, setApiError] = useState<string | null>(null);

  // Discovery & Matches state
  const [candidates, setCandidates] = useState<DiscoverCandidate[]>([]);
  const [antiScrollPolicy, setAntiScrollPolicy] = useState<string>("");
  const [loadingDiscover, setLoadingDiscover] = useState<boolean>(false);
  const [matches, setMatches] = useState<MatchItem[]>([]);
  const [selectedMatchId, setSelectedMatchId] = useState<string | null>(null);

  // Modals / Drawers
  const [composerOpen, setComposerOpen] = useState<boolean>(false);
  const [onboardingOpen, setOnboardingOpen] = useState<boolean>(false);
  const [compatTargetId, setCompatTargetId] = useState<string | null>(null);
  const [compatTargetProfile, setCompatTargetProfile] =
    useState<Profile | null>(null);

  // Load viewer + personas + matches
  const refreshIdentityAndMatches = useCallback(async (uid: string) => {
    try {
      const [me, allPersonas, myMatches] = await Promise.all([
        roxaApi.getMe(uid),
        roxaApi.getPersonas(uid),
        roxaApi.listMatches(uid),
      ]);
      setViewer(me);
      setPersonas(allPersonas);
      setMatches(myMatches);
      if (myMatches.length > 0) {
        setSelectedMatchId((prev) =>
          prev && myMatches.some((m) => m.id === prev) ? prev : myMatches[0].id
        );
      }
      setApiError(null);
    } catch (err) {
      setApiError(
        err instanceof Error
          ? `Backend unreachable (${err.message}) — ensure FastAPI is running on :8000`
          : "Could not reach Roxa API"
      );
    }
  }, []);

  // Load feed whenever viewer, mode, kind, or search changes
  const refreshFeed = useCallback(async () => {
    try {
      setLoadingFeed(true);
      const effectiveKind = activeTab === "hangouts" ? "hangout" : feedKind;
      const items = await roxaApi.getFeed(
        viewerId,
        mode,
        effectiveKind,
        feedSearch
      );
      setPosts(items);
      setApiError(null);
    } catch (err) {
      setApiError(
        err instanceof Error ? err.message : "Could not load Vibe Feed"
      );
    } finally {
      setLoadingFeed(false);
    }
  }, [viewerId, mode, feedKind, feedSearch, activeTab]);

  // Load Dual-Vector Curated Daily Slate (or targeted Qdrant hybrid query)
  const refreshDiscovery = useCallback(
    async (q: string = "") => {
      try {
        setLoadingDiscover(true);
        if (!q.trim()) {
          const slate = await roxaApi.getDailySlate(viewerId, mode, 4);
          setCandidates(slate.candidates);
          setAntiScrollPolicy(slate.anti_scroll_policy);
        } else {
          const list = await roxaApi.discoverPeople(viewerId, mode, q);
          setCandidates(list);
          setAntiScrollPolicy("");
        }
      } catch {
        // ignore
      } finally {
        setLoadingDiscover(false);
      }
    },
    [viewerId, mode]
  );

  useEffect(() => {
    refreshIdentityAndMatches(viewerId);
  }, [viewerId, refreshIdentityAndMatches]);

  useEffect(() => {
    if (activeTab === "feed" || activeTab === "hangouts") {
      refreshFeed();
    } else if (activeTab === "discover") {
      refreshDiscovery();
    }
  }, [activeTab, refreshFeed, refreshDiscovery]);

  async function handleSparkAndOpenChat(
    targetUserId: string,
    initialInviteMessage?: string
  ) {
    try {
      const match = await roxaApi.sparkUser(viewerId, targetUserId, mode, "spark");
      if (initialInviteMessage) {
        await roxaApi.sendMessageRest(
          viewerId,
          match.id,
          initialInviteMessage,
          true
        );
      }
      const updatedMatches = await roxaApi.listMatches(viewerId);
      setMatches(updatedMatches);
      setSelectedMatchId(match.id);
      setCompatTargetId(null);
      setActiveTab("chat");
    } catch {
      // ignore
    }
  }

  const isDating = mode === "dating";

  return (
    <NavigationShell
      mode={mode}
      onModeChange={(nextMode) => setMode(nextMode)}
      activeTab={activeTab}
      onTabChange={(tab) => setActiveTab(tab)}
      viewer={viewer}
      personas={personas}
      onSwitchPersona={(uid) => setViewerId(uid)}
      onOpenComposer={() => setComposerOpen(true)}
      onOpenVoiceOnboarding={() => setOnboardingOpen(true)}
      unreadMatchesCount={matches.length}
    >
      {apiError && (
        <div className="mb-5 rounded-2xl border border-amber-400/30 bg-amber-500/10 px-4 py-3 text-xs text-amber-200">
          {apiError}
        </div>
      )}

      {/* TAB 1 & TAB 3: DUAL-MODE VIBE FEED & LOCAL HANGOUTS */}
      {(activeTab === "feed" || activeTab === "hangouts") && (
        <div className="mx-auto max-w-2xl space-y-5">
          {/* Editorial Hero Header */}
          <div className="flex flex-wrap items-end justify-between gap-3">
            <div>
              <div className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-zinc-400">
                <Sparkles
                  className={`h-3.5 w-3.5 ${
                    isDating ? "text-rose-400" : "text-cyan-400"
                  }`}
                />
                {activeTab === "hangouts"
                  ? "Real-Life Momentum • San Francisco"
                  : isDating
                  ? "Dating Discovery • Singles & Spontaneous Plans"
                  : "Social Discovery • Open Crews & Local Culture"}
              </div>
              <h1 className="mt-1 text-2xl font-extrabold tracking-tight text-white">
                {activeTab === "hangouts"
                  ? "Live Local Hangouts"
                  : isDating
                  ? "Tonight's Chemistry Feed"
                  : "Tonight's Social Pulse"}
              </h1>
            </div>

            <button
              onClick={() => setComposerOpen(true)}
              className="inline-flex items-center gap-1.5 rounded-2xl border border-white/15 bg-white/[0.05] px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-white/10"
            >
              <Plus className="h-3.5 w-3.5" />
              Post Plan
            </button>
          </div>

          {/* Filter Pills + Search */}
          <div className="flex flex-wrap items-center justify-between gap-3">
            {activeTab === "feed" && (
              <div className="flex flex-wrap gap-1.5">
                {[
                  { id: "all", label: "All Vibes", icon: Sparkles },
                  { id: "hangout", label: "Hangouts", icon: CalendarHeart },
                  { id: "voice_vibe", label: "Voice Prompts", icon: Mic },
                  { id: "moment", label: "Moments", icon: Flame },
                ].map((f) => {
                  const Icon = f.icon;
                  const selected = feedKind === f.id;
                  return (
                    <button
                      key={f.id}
                      onClick={() => setFeedKind(f.id)}
                      className={`inline-flex items-center gap-1.5 rounded-full border px-3.5 py-1.5 text-xs font-medium transition ${
                        selected
                          ? isDating
                            ? "border-rose-500/50 bg-rose-500/20 text-white"
                            : "border-cyan-400/50 bg-cyan-500/20 text-white"
                          : "border-white/10 bg-white/[0.03] text-zinc-400 hover:text-zinc-200"
                      }`}
                    >
                      <Icon className="h-3.5 w-3.5" />
                      {f.label}
                    </button>
                  );
                })}
              </div>
            )}

            <div className="relative min-w-[210px] flex-1 sm:max-w-xs">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-zinc-500" />
              <input
                type="text"
                value={feedSearch}
                onChange={(e) => setFeedSearch(e.target.value)}
                placeholder="Filter KBBQ, vinyl, skate, 35mm..."
                className="w-full rounded-full border border-white/10 bg-white/[0.03] py-1.5 pl-8 pr-3 text-xs text-zinc-200 placeholder-zinc-500 focus:border-white/25 focus:outline-none"
              />
            </div>
          </div>

          {/* Feed Stream */}
          {loadingFeed ? (
            <div className="space-y-4">
              {[1, 2, 3].map((i) => (
                <div
                  key={i}
                  className="h-56 animate-pulse rounded-3xl border border-white/5 bg-white/[0.03]"
                />
              ))}
            </div>
          ) : posts.length === 0 ? (
            <div className="glass-panel rounded-3xl p-10 text-center text-sm text-zinc-400">
              No posts match that filter yet — drop the first local hangout!
            </div>
          ) : (
            <div className="space-y-5">
              {posts.map((post) => (
                <VibeFeedCard
                  key={post.id}
                  post={post}
                  viewerId={viewerId}
                  activeMode={mode}
                  onPostUpdated={(updated) =>
                    setPosts((prev) =>
                      prev.map((p) => (p.id === updated.id ? updated : p))
                    )
                  }
                  onOpenCompatibility={(uid) => {
                    setCompatTargetProfile(post.author);
                    setCompatTargetId(uid);
                  }}
                  onStartChatWithUser={(uid) => handleSparkAndOpenChat(uid)}
                />
              ))}
            </div>
          )}
        </div>
      )}

      {/* TAB 2: DUAL-VECTOR DAILY SLATE + CROSS-ENCODER DISCOVERY */}
      {activeTab === "discover" && (
        <DiscoveryView
          candidates={candidates}
          activeMode={mode}
          loading={loadingDiscover}
          antiScrollPolicy={antiScrollPolicy}
          onSearchQuery={(q) => refreshDiscovery(q)}
          onOpenCompatibility={(uid, prof) => {
            setCompatTargetProfile(prof || null);
            setCompatTargetId(uid);
          }}
          onSparkAndChat={(uid) => handleSparkAndOpenChat(uid)}
          onOpenVoiceOnboarding={() => setOnboardingOpen(true)}
        />
      )}

      {/* TAB 4: LIVE WEBSOCKET CHAT + AI WINGMAN */}
      {activeTab === "chat" && (
        <LiveChatView
          matches={matches}
          selectedMatchId={selectedMatchId}
          onSelectMatch={(id) => setSelectedMatchId(id)}
          viewerId={viewerId}
          activeMode={mode}
          onOpenCompatibility={(uid) => {
            setCompatTargetProfile(null);
            setCompatTargetId(uid);
          }}
        />
      )}

      {/* Post / Hangout Composer Modal */}
      <PostComposerModal
        open={composerOpen}
        onClose={() => setComposerOpen(false)}
        viewerId={viewerId}
        defaultMode={mode}
        onCreated={(created) => {
          setPosts((prev) => [created, ...prev]);
        }}
      />

      {/* Zero-Typing Voice Vibe Onboarding Modal */}
      <VoiceOnboardingModal
        open={onboardingOpen}
        onClose={() => setOnboardingOpen(false)}
        viewerId={viewerId}
        activeMode={mode}
        onCompleted={(updatedProf) => {
          setViewer(updatedProf);
          void refreshIdentityAndMatches(viewerId);
          void refreshDiscovery();
        }}
      />

      {/* AI Compatibility Breakdown Drawer */}
      <CompatibilityDrawer
        targetUserId={compatTargetId}
        targetProfile={compatTargetProfile}
        viewerId={viewerId}
        activeMode={mode}
        onClose={() => setCompatTargetId(null)}
        onSendHangoutInvite={(uid, inviteText) =>
          handleSparkAndOpenChat(uid, inviteText)
        }
      />
    </NavigationShell>
  );
}
