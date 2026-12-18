"use client";

import React, { useState } from "react";
import {
  ArrowLeftRight,
  BadgeCheck,
  Compass,
  MapPin,
  MessageCircleHeart,
  Mic,
  Search,
  Sparkles,
  Volume2,
} from "lucide-react";
import type { ActiveMode, DiscoverCandidate, Profile } from "@/lib/types";
import { Avatar } from "./Avatar";

interface DiscoveryViewProps {
  candidates: DiscoverCandidate[];
  activeMode: ActiveMode;
  loading: boolean;
  antiScrollPolicy?: string;
  onSearchQuery: (q: string) => void;
  onOpenCompatibility: (targetUserId: string, profile?: Profile) => void;
  onSparkAndChat: (targetUserId: string) => void;
  onOpenVoiceOnboarding?: () => void;
}

const SAMPLE_VIBE_QUERIES = [
  "Vinyl house & late-night KBBQ",
  "35mm cinema & natural wine",
  "Dogpatch bouldering & birria tacos",
  "Roller skating & dim sum",
  "Open decks & analog synths",
];

export function DiscoveryView({
  candidates,
  activeMode,
  loading,
  antiScrollPolicy,
  onSearchQuery,
  onOpenCompatibility,
  onSparkAndChat,
  onOpenVoiceOnboarding,
}: DiscoveryViewProps) {
  const [query, setQuery] = useState("");
  const isDating = activeMode === "dating";

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    onSearchQuery(query);
  }

  return (
    <div className="space-y-6">
      {/* Dual-Vector Curated Daily Slate Hero */}
      <div className="rounded-3xl border border-white/10 bg-[#101018]/90 p-5 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="inline-flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-violet-400">
              <Compass className="h-3.5 w-3.5" />
              Dual-Vector Qdrant Cosine • BM25 RRF • Cross-Encoder Reranked
            </div>
            <h1 className="mt-1 text-xl font-bold text-white sm:text-2xl">
              {isDating
                ? "Today's High-Signal Dating Slate"
                : "Today's High-Signal Friends & Crew Slate"}
            </h1>
            <p className="mt-1 text-xs text-zinc-400">
              {antiScrollPolicy ||
                "Ranked bidirectionally (Your Desired ↔ Their Vibe & Their Desired ↔ Your Vibe). Zero swipe decks, zero infinite scroll."}
            </p>
          </div>

          {onOpenVoiceOnboarding && (
            <button
              type="button"
              onClick={onOpenVoiceOnboarding}
              className="inline-flex items-center gap-2 rounded-2xl border border-emerald-400/35 bg-emerald-500/15 px-4 py-2 text-xs font-bold text-emerald-200 transition hover:bg-emerald-500/25"
            >
              <Mic className="h-3.5 w-3.5 text-emerald-300" />
              Recalibrate via Voice Interview
            </button>
          )}
        </div>

        <form onSubmit={handleSubmit} className="mt-4 flex gap-2">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-zinc-400" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Optional: search a specific tonight plan (or leave blank for your Dual-Vector Daily Slate)..."
              className="w-full rounded-2xl border border-white/10 bg-black/40 py-2.5 pl-10 pr-4 text-sm text-white placeholder-zinc-500 focus:border-violet-400 focus:outline-none"
            />
          </div>
          <button
            type="submit"
            className={`rounded-2xl px-5 py-2.5 text-xs font-semibold text-white transition ${
              isDating
                ? "bg-gradient-to-r from-rose-500 to-fuchsia-600"
                : "bg-gradient-to-r from-cyan-500 to-violet-600"
            }`}
          >
            Rank Vibes
          </button>
        </form>

        <div className="mt-3 flex flex-wrap gap-1.5">
          {SAMPLE_VIBE_QUERIES.map((chip) => (
            <button
              key={chip}
              onClick={() => {
                setQuery(chip);
                onSearchQuery(chip);
              }}
              className="rounded-full border border-white/[0.08] bg-white/[0.03] px-3 py-1 text-xs text-zinc-300 transition hover:border-white/25 hover:text-white"
            >
              {chip}
            </button>
          ))}
          {query && (
            <button
              onClick={() => {
                setQuery("");
                onSearchQuery("");
              }}
              className="rounded-full border border-rose-500/30 bg-rose-500/10 px-3 py-1 text-xs text-rose-300"
            >
              Back to Curated Daily Slate
            </button>
          )}
        </div>
      </div>

      {/* Explainable Daily Slate Grid */}
      {loading ? (
        <div className="grid gap-5 md:grid-cols-2">
          {[1, 2, 3, 4].map((n) => (
            <div
              key={n}
              className="h-80 animate-pulse rounded-3xl border border-white/5 bg-white/[0.03]"
            />
          ))}
        </div>
      ) : (
        <div className="grid gap-5 md:grid-cols-2">
          {candidates.map((cand) => {
            const p = cand.profile;
            const fwdPct = Math.round(
              (cand.my_desired_to_their_actual ?? cand.vector_score) * 100
            );
            const revPct = Math.round(
              (cand.their_desired_to_my_actual ?? cand.vector_score) * 100
            );
            const sharedValues = cand.shared_values || [];
            const hooks = cand.voice_grounded_hooks || [];

            return (
              <div
                key={p.user_id}
                className="group relative flex flex-col justify-between overflow-hidden rounded-3xl border border-white/[0.09] bg-[#101018]/90 p-5 transition hover:border-white/20"
              >
                <div
                  className={`pointer-events-none absolute inset-x-0 top-0 h-28 bg-gradient-to-b opacity-40 ${p.cover_gradient}`}
                />

                <div className="relative space-y-3.5">
                  <div className="flex items-start justify-between gap-3">
                    <div className="flex items-center gap-3">
                      <Avatar
                        src={p.avatar_url}
                        name={p.display_name}
                        online={p.online}
                        size="lg"
                      />
                      <div>
                        <div className="flex items-center gap-1.5">
                          <h3 className="text-base font-bold text-white">
                            {p.display_name}, {p.age}
                          </h3>
                          {p.is_verified && (
                            <BadgeCheck className="h-4 w-4 text-cyan-400" />
                          )}
                        </div>
                        <div className="flex items-center gap-1 text-xs text-zinc-400">
                          <MapPin className="h-3 w-3" />
                          {p.neighborhood} • {p.pronouns}
                        </div>
                      </div>
                    </div>

                    <button
                      onClick={() => onOpenCompatibility(p.user_id, p)}
                      className={`inline-flex items-center gap-1 rounded-full border px-3 py-1 text-xs font-bold transition hover:scale-105 ${
                        isDating
                          ? "border-rose-500/40 bg-rose-500/15 text-rose-200"
                          : "border-cyan-400/40 bg-cyan-500/15 text-cyan-200"
                      }`}
                    >
                      <Sparkles className="h-3.5 w-3.5" />
                      {cand.vibe_score}% Mutual Fit
                    </button>
                  </div>

                  {/* Bidirectional Dual-Vector Explainability Pill */}
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-2xl border border-violet-400/20 bg-violet-500/10 px-3 py-2 text-[11px] text-violet-200">
                    <span className="inline-flex items-center gap-1.5 font-semibold">
                      <ArrowLeftRight className="h-3.5 w-3.5 text-violet-400" />
                      You → Them: {fwdPct}% cos • Them → You: {revPct}% cos
                    </span>
                    {sharedValues.length > 0 && (
                      <span className="text-emerald-300">
                        Values: {sharedValues.slice(0, 2).join(" • ")}
                      </span>
                    )}
                  </div>

                  <p className="text-sm leading-relaxed text-zinc-200">
                    {p.bio}
                  </p>

                  {/* Voice-Grounded Hooks & Communication Cadence */}
                  {(hooks.length > 0 || cand.complementary_cadence) && (
                    <div className="space-y-1.5 rounded-2xl border border-white/[0.08] bg-black/35 p-3 text-xs">
                      <div className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-rose-300">
                        <Volume2 className="h-3.5 w-3.5" />
                        Why You Click (Voice-Grounded)
                      </div>
                      {hooks.slice(0, 2).map((h, idx) => (
                        <p key={idx} className="text-zinc-200 leading-relaxed">
                          • {h}
                        </p>
                      ))}
                      {cand.complementary_cadence && (
                        <p className="text-[11px] text-cyan-300 pt-0.5">
                          ⏱ Rhythm: {cand.complementary_cadence}
                        </p>
                      )}
                    </div>
                  )}

                  {/* Tags with shared highlight */}
                  <div className="flex flex-wrap gap-1.5">
                    {p.vibe_tags.map((tag) => {
                      const isShared = cand.shared_tags.some(
                        (s) => s.toLowerCase() === tag.toLowerCase()
                      );
                      return (
                        <span
                          key={tag}
                          className={`rounded-full border px-2.5 py-0.5 text-[11px] ${
                            isShared
                              ? "border-amber-400/40 bg-amber-500/15 font-medium text-amber-200"
                              : "border-white/10 bg-white/[0.03] text-zinc-400"
                          }`}
                        >
                          {isShared ? `✦ ${tag}` : tag}
                        </span>
                      );
                    })}
                  </div>
                </div>

                {/* Actions */}
                <div className="relative mt-5 flex items-center gap-2.5 border-t border-white/[0.07] pt-4">
                  <button
                    onClick={() => onOpenCompatibility(p.user_id, p)}
                    className="flex-1 rounded-xl border border-white/15 bg-white/[0.04] py-2.5 text-xs font-semibold text-zinc-200 transition hover:bg-white/10"
                  >
                    Deep Compatibility
                  </button>
                  <button
                    onClick={() => onSparkAndChat(p.user_id)}
                    className={`flex flex-1 items-center justify-center gap-1.5 rounded-xl py-2.5 text-xs font-semibold text-white shadow-lg transition hover:opacity-95 ${
                      isDating
                        ? "bg-gradient-to-r from-rose-500 to-fuchsia-600 shadow-rose-500/20"
                        : "bg-gradient-to-r from-cyan-500 to-violet-600 shadow-cyan-500/20"
                    }`}
                  >
                    <MessageCircleHeart className="h-3.5 w-3.5" />
                    Voice Opener &amp; Chat
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
