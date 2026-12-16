"use client";

import React, { useEffect, useState } from "react";
import {
  CalendarHeart,
  Cpu,
  MessageCircleHeart,
  RefreshCw,
  Sparkles,
  X,
  Zap,
} from "lucide-react";
import { roxaApi } from "@/lib/api";
import type {
  ActiveMode,
  CompatibilityResponse,
  Profile,
} from "@/lib/types";
import { Avatar } from "./Avatar";

interface CompatibilityDrawerProps {
  targetUserId: string | null;
  targetProfile?: Profile | null;
  viewerId: string;
  activeMode: ActiveMode;
  onClose: () => void;
  onSendHangoutInvite: (targetUserId: string, inviteText: string) => void;
}

export function CompatibilityDrawer({
  targetUserId,
  targetProfile,
  viewerId,
  activeMode,
  onClose,
  onSendHangoutInvite,
}: CompatibilityDrawerProps) {
  const [data, setData] = useState<CompatibilityResponse | null>(null);
  const [profile, setProfile] = useState<Profile | null>(targetProfile || null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!targetUserId) return;
    let cancelled = false;
    async function load(force = false) {
      try {
        setLoading(true);
        setError(null);
        const [compatRes, personas] = await Promise.all([
          roxaApi.analyzeCompatibility(viewerId, targetUserId!, force),
          targetProfile
            ? Promise.resolve(null)
            : roxaApi.getPersonas(viewerId),
        ]);
        if (cancelled) return;
        setData(compatRes);
        if (targetProfile) {
          setProfile(targetProfile);
        } else if (personas) {
          setProfile(
            personas.find((p) => p.user_id === targetUserId) || null
          );
        }
      } catch (err) {
        if (!cancelled) {
          setError(
            err instanceof Error
              ? err.message
              : "Failed to run AI Compatibility Agent"
          );
        }
      } finally {
        if (!cancelled) setLoading(false);
      }
    }
    load(false);
    return () => {
      cancelled = true;
    };
  }, [targetUserId, viewerId, targetProfile]);

  async function handleForceRefresh() {
    if (!targetUserId) return;
    try {
      setLoading(true);
      const fresh = await roxaApi.analyzeCompatibility(
        viewerId,
        targetUserId,
        true
      );
      setData(fresh);
    } catch {
      // ignore
    } finally {
      setLoading(false);
    }
  }

  if (!targetUserId) return null;

  const isDating = activeMode === "dating";

  return (
    <div className="fixed inset-0 z-50 flex justify-end bg-black/70 backdrop-blur-sm">
      <div className="flex h-full w-full max-w-md flex-col border-l border-white/15 bg-[#0C0C13] p-6 shadow-2xl overflow-y-auto">
        {/* Header */}
        <div className="flex items-center justify-between">
          <div className="inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.04] px-3 py-1 text-xs font-semibold text-zinc-200">
            <Sparkles className="h-3.5 w-3.5 text-rose-400" />
            LangGraph Compatibility Agent
          </div>
          <button
            onClick={onClose}
            className="rounded-full p-1.5 text-zinc-400 hover:bg-white/10 hover:text-white"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        {/* Profile Summary */}
        {profile && (
          <div className="mt-5 flex items-center gap-3.5 rounded-2xl border border-white/10 bg-white/[0.03] p-3.5">
            <Avatar
              src={profile.avatar_url}
              name={profile.display_name}
              online={profile.online}
              size="lg"
            />
            <div className="min-w-0 flex-1">
              <div className="font-bold text-white">
                {profile.display_name}, {profile.age}
              </div>
              <div className="text-xs text-zinc-400">
                {profile.neighborhood} • {profile.pronouns}
              </div>
              <div className="mt-1 truncate text-xs text-zinc-300">
                {profile.looking_for}
              </div>
            </div>
          </div>
        )}

        {loading && !data ? (
          <div className="my-16 flex flex-col items-center justify-center gap-3 text-center">
            <div className="h-10 w-10 animate-spin rounded-full border-2 border-rose-500 border-t-transparent" />
            <p className="text-sm font-medium text-zinc-300">
              Embedding vibes in Qdrant &amp; synthesizing shared hooks...
            </p>
          </div>
        ) : error ? (
          <div className="mt-6 rounded-2xl border border-rose-500/30 bg-rose-500/10 p-4 text-xs text-rose-200">
            {error}
          </div>
        ) : data ? (
          <div className="mt-5 space-y-5">
            {/* Score Hero */}
            <div
              className={`rounded-3xl border p-5 ${
                isDating
                  ? "border-rose-500/30 bg-gradient-to-br from-rose-500/15 via-fuchsia-600/10 to-transparent"
                  : "border-cyan-400/30 bg-gradient-to-br from-cyan-500/15 via-violet-600/10 to-transparent"
              }`}
            >
              <div className="flex items-center justify-between">
                <div>
                  <div className="text-xs font-medium uppercase tracking-wider text-zinc-400">
                    Calibrated Vibe Score
                  </div>
                  <div className="mt-1 flex items-baseline gap-2">
                    <span className="text-4xl font-extrabold tracking-tight text-white">
                      {data.report.vibe_score}%
                    </span>
                    <span className="text-xs text-zinc-400">
                      ({data.vector_score.toFixed(2)} Qdrant cosine)
                    </span>
                  </div>
                </div>
                <button
                  onClick={handleForceRefresh}
                  disabled={loading}
                  title="Re-run LangGraph Compatibility Agent"
                  className="rounded-xl border border-white/10 bg-white/5 p-2 text-zinc-300 hover:bg-white/10"
                >
                  <RefreshCw
                    className={`h-4 w-4 ${loading ? "animate-spin" : ""}`}
                  />
                </button>
              </div>
              <h3 className="mt-3 text-base font-bold leading-snug text-white">
                {data.report.headline}
              </h3>
              <p className="mt-2 text-xs leading-relaxed text-zinc-300">
                {data.report.summary}
              </p>
            </div>

            {/* Shared Hooks Evidence */}
            <div className="space-y-2.5">
              <h4 className="text-xs font-semibold uppercase tracking-wider text-zinc-400">
                Why You Vibe (Grounded Hooks)
              </h4>
              {data.report.shared_hooks.map((hook, i) => (
                <div
                  key={i}
                  className="rounded-2xl border border-white/[0.08] bg-white/[0.03] p-3.5"
                >
                  <div className="flex items-center gap-1.5 text-xs font-semibold text-white">
                    <Zap className="h-3.5 w-3.5 text-amber-400" />
                    {hook.theme}
                  </div>
                  <p className="mt-1 text-xs leading-relaxed text-zinc-400">
                    {hook.evidence}
                  </p>
                </div>
              ))}
            </div>

            {/* Energy Dynamic */}
            <div className="rounded-2xl border border-white/[0.08] bg-white/[0.02] p-3.5">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-zinc-400">
                Chemistry &amp; Energy Dynamic
              </div>
              <p className="mt-1 text-xs leading-relaxed text-zinc-200">
                {data.report.energy_dynamic}
              </p>
            </div>

            {/* Suggested First IRL Hangout + 1-Click Send */}
            <div className="rounded-2xl border border-emerald-400/25 bg-emerald-500/10 p-4">
              <div className="flex items-center gap-1.5 text-xs font-semibold text-emerald-300">
                <CalendarHeart className="h-4 w-4" />
                Suggested First IRL Hangout
              </div>
              <p className="mt-1.5 text-xs leading-relaxed text-zinc-100">
                {data.report.suggested_first_hangout}
              </p>
              <button
                onClick={() =>
                  onSendHangoutInvite(
                    targetUserId,
                    `Hey! Roxa spotted our shared vibe — down to try this? ${data.report.suggested_first_hangout}`
                  )
                }
                className="mt-3 flex w-full items-center justify-center gap-2 rounded-xl bg-white py-2.5 text-xs font-bold text-[#07070A] shadow transition hover:bg-zinc-200"
              >
                <MessageCircleHeart className="h-4 w-4" />
                Spark &amp; Send This Hangout Plan
              </button>
            </div>

            {/* Hybrid Routing Telemetry */}
            <div className="rounded-xl border border-white/[0.06] bg-black/40 p-3 text-[11px] text-zinc-400">
              <div className="flex items-center gap-1.5 font-medium text-zinc-300">
                <Cpu className="h-3.5 w-3.5 text-violet-400" />
                Observability &amp; Routing
              </div>
              {data.cached ? (
                <p className="mt-1">Served from Redis Compatibility Cache (0 ms LLM cost).</p>
              ) : (
                data.routing.map((r, idx) => (
                  <p key={idx} className="mt-1">
                    Node <span className="text-zinc-200">{r.node}</span> •{" "}
                    <span className="text-violet-300">
                      {r.provider}/{r.model}
                    </span>{" "}
                    ({r.latency_ms} ms{r.fallback_used ? ", cloud fallback" : ""})
                  </p>
                ))
              )}
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}
