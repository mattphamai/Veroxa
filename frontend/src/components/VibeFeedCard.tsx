"use client";

import React, { useRef, useState } from "react";
import {
  BadgeCheck,
  CalendarClock,
  Check,
  MapPin,
  MessageCircle,
  Pause,
  Play,
  Sparkles,
  Users,
  Volume2,
} from "lucide-react";
import { roxaApi } from "@/lib/api";
import type { ActiveMode, VibePost } from "@/lib/types";
import { Avatar } from "./Avatar";

interface VibeFeedCardProps {
  post: VibePost;
  viewerId: string;
  activeMode: ActiveMode;
  onPostUpdated: (updated: VibePost) => void;
  onOpenCompatibility: (targetUserId: string) => void;
  onStartChatWithUser: (targetUserId: string) => void;
}

const QUICK_EMOJIS = ["🔥", "✨", "❤️‍🔥", "🥂", "🎧"];

export function VibeFeedCard({
  post,
  viewerId,
  activeMode,
  onPostUpdated,
  onOpenCompatibility,
  onStartChatWithUser,
}: VibeFeedCardProps) {
  const [isPlaying, setIsPlaying] = useState(false);
  const [playProgress, setPlayProgress] = useState(0);
  const [loadingAudio, setLoadingAudio] = useState(false);
  const [joining, setJoining] = useState(false);
  const audioRef = useRef<HTMLAudioElement | null>(null);

  const isDating = activeMode === "dating";
  const isSelf = post.author.user_id === viewerId;

  async function handleToggleVoice() {
    if (isPlaying && audioRef.current) {
      audioRef.current.pause();
      setIsPlaying(false);
      return;
    }
    try {
      setLoadingAudio(true);
      const preview = await roxaApi.getVoicePreview(viewerId, post.id);
      const audio = new Audio(
        `data:audio/wav;base64,${preview.audio_wav_base64}`
      );
      audioRef.current = audio;
      audio.ontimeupdate = () => {
        if (audio.duration > 0) {
          setPlayProgress(audio.currentTime / audio.duration);
        }
      };
      audio.onended = () => {
        setIsPlaying(false);
        setPlayProgress(0);
      };
      await audio.play();
      setIsPlaying(true);
    } catch {
      setIsPlaying(false);
    } finally {
      setLoadingAudio(false);
    }
  }

  async function handleReact(emoji: string) {
    try {
      const updated = await roxaApi.toggleReaction(viewerId, post.id, emoji);
      onPostUpdated(updated);
    } catch {
      // ignore transient failures
    }
  }

  async function handleJoinHangout() {
    try {
      setJoining(true);
      const updated = await roxaApi.toggleJoinHangout(viewerId, post.id);
      onPostUpdated(updated);
    } catch {
      // ignore
    } finally {
      setJoining(false);
    }
  }

  const bars = post.waveform || [
    0.35, 0.62, 0.78, 0.52, 0.9, 0.68, 0.44, 0.85, 0.95, 0.6, 0.48, 0.82, 0.73,
    0.92, 0.56, 0.4, 0.77, 0.88, 0.65, 0.5, 0.72, 0.84, 0.58, 0.43,
  ];

  return (
    <article className="group relative overflow-hidden rounded-3xl border border-white/[0.08] bg-[#101017]/90 p-5 shadow-xl transition-all duration-300 hover:border-white/[0.16] sm:p-6">
      {/* Subtle top accent gradient */}
      <div
        className={`pointer-events-none absolute inset-x-0 top-0 h-24 bg-gradient-to-b opacity-35 ${post.author.cover_gradient}`}
      />

      {/* Author Header */}
      <div className="relative flex items-start justify-between gap-3">
        <div className="flex items-center gap-3">
          <Avatar
            src={post.author.avatar_url}
            name={post.author.display_name}
            online={post.author.online}
            size="md"
          />
          <div>
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="font-semibold text-white">
                {post.author.display_name}, {post.author.age}
              </span>
              {post.author.is_verified && (
                <BadgeCheck className="h-4 w-4 text-cyan-400" />
              )}
              <span className="text-xs text-zinc-400">
                • {post.author.neighborhood}
              </span>
            </div>
            <div className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-zinc-400">
              <span>{post.author.handle}</span>
              <span className="rounded-full border border-white/10 bg-white/[0.04] px-2 py-0.5 text-[10px] uppercase tracking-wide text-zinc-300">
                {post.kind === "hangout"
                  ? "Live Hangout"
                  : post.kind === "voice_vibe"
                  ? "Voice Vibe"
                  : "Moment"}
              </span>
            </div>
          </div>
        </div>

        {/* AI Vibe Match Pill */}
        {!isSelf && post.vibe_match_score && (
          <button
            onClick={() => onOpenCompatibility(post.author.user_id)}
            title="Inspect AI Vibe Compatibility Breakdown"
            className={`flex shrink-0 items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-semibold transition hover:scale-105 ${
              isDating
                ? "border-rose-500/35 bg-rose-500/15 text-rose-200 hover:bg-rose-500/25"
                : "border-cyan-400/35 bg-cyan-500/15 text-cyan-200 hover:bg-cyan-500/25"
            }`}
          >
            <Sparkles className="h-3.5 w-3.5" />
            {post.vibe_match_score}% Vibe
          </button>
        )}
      </div>

      {/* Card Body by Kind */}
      <div className="relative mt-4 space-y-4">
        {/* 1. LIVE LOCAL HANGOUT BANNER */}
        {post.kind === "hangout" && (
          <div className="rounded-2xl border border-white/10 bg-gradient-to-br from-white/[0.06] to-white/[0.02] p-4">
            <div className="flex flex-wrap items-start justify-between gap-2">
              <div>
                <div className="inline-flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-emerald-400">
                  <span className="h-1.5 w-1.5 rounded-full bg-emerald-400 animate-ping" />
                  Happening Locally
                </div>
                <h3 className="mt-1 text-lg font-bold text-white">
                  {post.hangout_title || "Spontaneous Local Hangout"}
                </h3>
              </div>
              {post.spots_left !== null && (
                <span className="rounded-full border border-amber-400/30 bg-amber-500/10 px-3 py-1 text-xs font-semibold text-amber-200">
                  {post.spots_left === 0
                    ? "Full Crew"
                    : `${post.spots_left} of ${post.max_spots} spots open`}
                </span>
              )}
            </div>

            <div className="mt-3 flex flex-wrap gap-3 text-xs text-zinc-300">
              {post.location_name && (
                <span className="inline-flex items-center gap-1.5 rounded-lg bg-black/30 px-2.5 py-1">
                  <MapPin className="h-3.5 w-3.5 text-rose-400" />
                  {post.location_name}
                </span>
              )}
              {post.hangout_time && (
                <span className="inline-flex items-center gap-1.5 rounded-lg bg-black/30 px-2.5 py-1">
                  <CalendarClock className="h-3.5 w-3.5 text-cyan-400" />
                  {post.hangout_time}
                </span>
              )}
            </div>

            {/* Joined Avatars + Join CTA */}
            <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-white/[0.07] pt-3">
              <div className="flex items-center gap-2">
                <div className="flex -space-x-2">
                  {post.joined_profiles.slice(0, 5).map((p) => (
                    <Avatar
                      key={p.user_id}
                      src={p.avatar_url}
                      name={p.display_name}
                      size="xs"
                      className="ring-2 ring-[#101017] rounded-full"
                    />
                  ))}
                </div>
                <span className="text-xs text-zinc-400">
                  <Users className="mr-1 inline h-3.5 w-3.5" />
                  {post.joined_count} going
                </span>
              </div>

              <div className="flex items-center gap-2">
                {!isSelf && (
                  <button
                    onClick={() => onStartChatWithUser(post.author.user_id)}
                    className="inline-flex items-center gap-1.5 rounded-xl border border-white/10 bg-white/[0.05] px-3 py-1.5 text-xs font-medium text-zinc-200 transition hover:bg-white/10"
                  >
                    <MessageCircle className="h-3.5 w-3.5" />
                    DM Host
                  </button>
                )}
                <button
                  onClick={handleJoinHangout}
                  disabled={
                    joining || (!post.viewer_joined && post.spots_left === 0)
                  }
                  className={`inline-flex items-center gap-1.5 rounded-xl px-4 py-1.5 text-xs font-semibold transition ${
                    post.viewer_joined
                      ? "border border-emerald-400/40 bg-emerald-500/20 text-emerald-200"
                      : isDating
                      ? "bg-gradient-to-r from-rose-500 to-fuchsia-600 text-white shadow-md shadow-rose-500/20 hover:opacity-95"
                      : "bg-gradient-to-r from-cyan-500 to-violet-600 text-white shadow-md shadow-cyan-500/20 hover:opacity-95"
                  }`}
                >
                  {post.viewer_joined ? (
                    <>
                      <Check className="h-3.5 w-3.5" />
                      You&apos;re In
                    </>
                  ) : (
                    "Join Hangout"
                  )}
                </button>
              </div>
            </div>
          </div>
        )}

        {/* 2. VOICE VIBE INTERACTIVE WAVEFORM PLAYER */}
        {post.kind === "voice_vibe" && (
          <div className="rounded-2xl border border-fuchsia-500/20 bg-gradient-to-r from-fuchsia-500/10 via-violet-500/10 to-cyan-500/10 p-4">
            <div className="flex items-center gap-3.5">
              <button
                onClick={handleToggleVoice}
                disabled={loadingAudio}
                aria-label="Play voice vibe"
                className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-white text-[#07070A] shadow-lg transition hover:scale-105 active:scale-95"
              >
                {isPlaying ? (
                  <Pause className="h-4 w-4 fill-current" />
                ) : (
                  <Play className="ml-0.5 h-4 w-4 fill-current" />
                )}
              </button>

              <div className="flex-1">
                <div className="mb-1.5 flex items-center justify-between text-[11px] font-medium text-zinc-300">
                  <span className="inline-flex items-center gap-1">
                    <Volume2 className="h-3.5 w-3.5 text-fuchsia-400" />
                    Voice Vibe Prompt • 16 kHz WAV
                  </span>
                  <span className="text-zinc-400">
                    {loadingAudio
                      ? "Synthesizing..."
                      : isPlaying
                      ? "Playing..."
                      : "Tap to listen"}
                  </span>
                </div>
                <div className="flex h-8 items-center gap-1">
                  {bars.map((amp, idx) => {
                    const activeBar =
                      isPlaying && idx / bars.length <= playProgress;
                    return (
                      <div
                        key={idx}
                        style={{ height: `${Math.max(20, amp * 100)}%` }}
                        className={`flex-1 rounded-full transition-all duration-150 ${
                          activeBar
                            ? "bg-gradient-to-t from-rose-400 to-cyan-300"
                            : "bg-white/25"
                        }`}
                      />
                    );
                  })}
                </div>
              </div>
            </div>

            {post.voice_transcript && (
              <p className="mt-3 border-t border-white/10 pt-2.5 text-xs italic leading-relaxed text-zinc-300">
                &ldquo;{post.voice_transcript}&rdquo;
              </p>
            )}
          </div>
        )}

        {/* Main Caption */}
        <p className="text-[15px] leading-relaxed text-zinc-200">
          {post.content}
        </p>

        {/* Optional Editorial Photo */}
        {post.media_url && (
          <div className="overflow-hidden rounded-2xl border border-white/10">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img
              src={post.media_url}
              alt={post.content.slice(0, 48)}
              className="max-h-80 w-full object-cover transition duration-500 group-hover:scale-[1.01]"
            />
          </div>
        )}

        {/* Vibe Tags */}
        {post.vibe_tags.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {post.vibe_tags.map((tag) => (
              <span
                key={tag}
                className="rounded-full border border-white/[0.08] bg-white/[0.03] px-2.5 py-1 text-xs text-zinc-300"
              >
                #{tag}
              </span>
            ))}
          </div>
        )}
      </div>

      {/* Footer: Interactive Reactions + Quick Spark/Chat */}
      <div className="relative mt-5 flex flex-wrap items-center justify-between gap-2 border-t border-white/[0.07] pt-3.5">
        <div className="flex flex-wrap items-center gap-1.5">
          {QUICK_EMOJIS.map((emoji) => {
            const count = post.reactions[emoji] || 0;
            const active = post.viewer_reactions.includes(emoji);
            return (
              <button
                key={emoji}
                onClick={() => handleReact(emoji)}
                className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-xs transition ${
                  active
                    ? "border-rose-500/40 bg-rose-500/20 text-white"
                    : "border-white/[0.07] bg-white/[0.02] text-zinc-400 hover:border-white/20 hover:text-zinc-200"
                }`}
              >
                <span>{emoji}</span>
                {count > 0 && <span className="font-medium">{count}</span>}
              </button>
            );
          })}
        </div>

        {!isSelf && (
          <div className="flex items-center gap-2">
            <button
              onClick={() => onOpenCompatibility(post.author.user_id)}
              className="rounded-xl border border-white/10 bg-white/[0.04] px-3 py-1.5 text-xs font-medium text-zinc-300 transition hover:bg-white/10 hover:text-white"
            >
              Why We Vibe
            </button>
            <button
              onClick={() => onStartChatWithUser(post.author.user_id)}
              className="inline-flex items-center gap-1.5 rounded-xl bg-white/10 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-white/20"
            >
              <MessageCircle className="h-3.5 w-3.5" />
              Spark &amp; Chat
            </button>
          </div>
        )}
      </div>
    </article>
  );
}
