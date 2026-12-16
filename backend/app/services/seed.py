"""Rich, realistic demo personas, Dual-Mode Vibe Feed posts, Hangouts, and Matches."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_password
from app.models.entities import Match, Message, Profile, User, VibePost

DEMO_VIEWER_ID = "usr_alex"

DEMO_PERSONAS = [
    {
        "id": "usr_alex",
        "email": "alex@roxa.app",
        "handle": "@alex.rivera",
        "display_name": "Alex Rivera",
        "age": 26,
        "pronouns": "they/he",
        "city": "San Francisco",
        "neighborhood": "Mission District",
        "avatar_url": "https://images.unsplash.com/photo-1534528741775-53994a69daeb?w=400&auto=format&fit=crop&q=80",
        "cover_gradient": "from-rose-500/35 via-purple-600/20 to-zinc-950",
        "bio": "Product designer by day, vinyl digger & late-night KBBQ instigator by night. Building weird hardware synths and hunting the best espresso tonic in SF.",
        "vibe_tags": [
            "Vinyl House",
            "Late-Night KBBQ",
            "Bouldering",
            "Analog Synths",
            "Film Photography",
        ],
        "vibe_prompts": [
            {
                "question": "My ideal spontaneous Tuesday night",
                "answer": "Catching an intimate listening-bar set in the Mission, splitting spicy rice cakes, and debating A24 endings.",
            },
            {
                "question": "Green flag I look for immediately",
                "answer": "You're kind to bartenders and actually follow through on 'we should hang soon'.",
            },
        ],
        "current_mode": "both",
        "looking_for": "Intentional chemistry & spontaneous creative crew",
        "status_text": "Hunting vinyl on Valencia St • down for espresso tonics",
    },
    {
        "id": "usr_maya",
        "email": "maya@roxa.app",
        "handle": "@maya.chen",
        "display_name": "Maya Chen",
        "age": 25,
        "pronouns": "she/her",
        "city": "San Francisco",
        "neighborhood": "Hayes Valley",
        "avatar_url": "https://images.unsplash.com/photo-1517841905240-472988babdf9?w=400&auto=format&fit=crop&q=80",
        "cover_gradient": "from-pink-500/40 via-rose-600/20 to-zinc-950",
        "bio": "Sound designer + ceramicist. Always carrying a Contax T2 and down for listening bars, late-night KBBQ, or sunrise coastal drives.",
        "vibe_tags": [
            "Vinyl House",
            "Late-Night KBBQ",
            "Ceramics",
            "Film Photography",
            "Listening Bars",
        ],
        "vibe_prompts": [
            {
                "question": "A niche obsession I won't shut up about",
                "answer": "70s Japanese jazz-fusion pressings and glazing stoneware mugs at 11pm.",
            },
            {
                "question": "Best first date energy",
                "answer": "Skip the stiff dinner interview — let's hit a vinyl bar or night market where we can actually react to things together.",
            },
        ],
        "current_mode": "both",
        "looking_for": "Real romantic spark + music-obsessed friends",
        "status_text": "Spinning ambient house records tonight",
    },
    {
        "id": "usr_julian",
        "email": "julian@roxa.app",
        "handle": "@julian.vance",
        "display_name": "Julian Vance",
        "age": 28,
        "pronouns": "he/him",
        "city": "San Francisco",
        "neighborhood": "Dogpatch",
        "avatar_url": "https://images.unsplash.com/photo-1507003211169-0a1dd7228f2d?w=400&auto=format&fit=crop&q=80",
        "cover_gradient": "from-cyan-500/35 via-blue-600/20 to-zinc-950",
        "bio": "Robotics engineer & Dogpatch boulderer. Host Sunday rooftop pizza labs and collect obscure sci-fi paperbacks.",
        "vibe_tags": [
            "Bouldering",
            "Sourdough Pizza",
            "Sci-Fi",
            "Cold Plunge",
            "Indie Cinema",
        ],
        "vibe_prompts": [
            {
                "question": "Let's skip small talk and do this instead",
                "answer": "V4 problem session at Dogpatch Boulders followed by birria tacos.",
            },
            {
                "question": "Unpopular opinion I stand behind",
                "answer": "Ocean Beach cold plunges at 7am cure 90% of existential dread.",
            },
        ],
        "current_mode": "both",
        "looking_for": "Climbing partners, dinner crews & genuine connection",
        "status_text": "Heading to Dogpatch Boulders @ 6pm",
    },
    {
        "id": "usr_sora",
        "email": "sora@roxa.app",
        "handle": "@sora.takahashi",
        "display_name": "Sora Takahashi",
        "age": 24,
        "pronouns": "she/they",
        "city": "San Francisco",
        "neighborhood": "Inner Richmond",
        "avatar_url": "https://images.unsplash.com/photo-1524504388940-b1c1722653e1?w=400&auto=format&fit=crop&q=80",
        "cover_gradient": "from-violet-500/40 via-indigo-600/20 to-zinc-950",
        "bio": "Indie game artist, roller-skater, and Clement St dim sum evangelist. Looking for someone playful who actually likes going outside.",
        "vibe_tags": [
            "Roller Skating",
            "Late-Night KBBQ",
            "Indie Games",
            "Matcha",
            "Live DJ Sets",
        ],
        "vibe_prompts": [
            {
                "question": "You'll win me over fast if",
                "answer": "You bring chaotic good energy to Golden Gate skate Sundays or split crispy pork buns.",
            },
            {
                "question": "Current soundtrack",
                "answer": "Kaytranada, Fred again.., and city pop playlists while sketching shaders.",
            },
        ],
        "current_mode": "dating",
        "looking_for": "Playful dating with zero games",
        "status_text": "Golden Gate skate spot this Sunday!",
    },
    {
        "id": "usr_elena",
        "email": "elena@roxa.app",
        "handle": "@elena.rostova",
        "display_name": "Elena Rostova",
        "age": 27,
        "pronouns": "she/her",
        "city": "San Francisco",
        "neighborhood": "North Beach",
        "avatar_url": "https://images.unsplash.com/photo-1529626455594-4ff0802cfb7e?w=400&auto=format&fit=crop&q=80",
        "cover_gradient": "from-amber-500/35 via-rose-600/20 to-zinc-950",
        "bio": "Architectural lighting designer & espresso nerd. Always sketching in North Beach cafes or sneaking into midnight 35mm screenings at the Roxie.",
        "vibe_tags": [
            "35mm Cinema",
            "Architecture",
            "Natural Wine",
            "Film Photography",
            "Espresso Bars",
        ],
        "vibe_prompts": [
            {
                "question": "Two truths and a flex",
                "answer": "Designed lighting for an underground club in Berlin, own 400 photobooks, and pull a lethal cortado.",
            },
            {
                "question": "Ideal Friday night",
                "answer": "Natural wine bar on 18th St + a double feature at the Roxie Theater.",
            },
        ],
        "current_mode": "dating",
        "looking_for": "Slow-burn chemistry & late-night cinema dates",
        "status_text": "Roxie 35mm screening tonight — extra ticket!",
    },
    {
        "id": "usr_marcus",
        "email": "marcus@roxa.app",
        "handle": "@marcus.cole",
        "display_name": "Marcus Cole",
        "age": 29,
        "pronouns": "he/him",
        "city": "San Francisco",
        "neighborhood": "SoMa",
        "avatar_url": "https://images.unsplash.com/photo-1500648767791-00dcc994a43e?w=400&auto=format&fit=crop&q=80",
        "cover_gradient": "from-emerald-500/35 via-teal-700/20 to-zinc-950",
        "bio": "Audio ML researcher & weekend vinyl DJ. Throwing monthly open-decks afternoons with cold brew & house cuts.",
        "vibe_tags": [
            "Open Decks",
            "Vinyl House",
            "Analog Synths",
            "Run Club",
            "Specialty Coffee",
        ],
        "vibe_prompts": [
            {
                "question": "Why I'm on Roxa",
                "answer": "Meeting producers, dancers, and cool locals for daytime open-decks hangs.",
            }
        ],
        "current_mode": "social",
        "looking_for": "Music heads, B2B DJ friends & run club crew",
        "status_text": "Setting up Open Decks in SoMa Saturday",
    },
    {
        "id": "usr_chloe",
        "email": "chloe@roxa.app",
        "handle": "@chloe.navarro",
        "display_name": "Chloe Navarro",
        "age": 26,
        "pronouns": "she/her",
        "city": "San Francisco",
        "neighborhood": "Castro",
        "avatar_url": "https://images.unsplash.com/photo-1494790108377-be9c29b29330?w=400&auto=format&fit=crop&q=80",
        "cover_gradient": "from-fuchsia-500/35 via-violet-600/20 to-zinc-950",
        "bio": "Pastry R&D chef testing cardamom croissants by morning, salsa & mezcal enthusiast after dark.",
        "vibe_tags": [
            " Supper Clubs",
            "Mezcal Bars",
            "Pastry R&D",
            "Salsa Nights",
            "Farmers Markets",
        ],
        "vibe_prompts": [
            {
                "question": "My love language",
                "answer": "Dropping off still-warm test pastries and dragging you to live Latin jazz.",
            }
        ],
        "current_mode": "both",
        "looking_for": "Adventurous eaters & magnetic banter",
        "status_text": "Testing yuzu kouign-amann batches",
    },
]


async def ensure_seeded(session: AsyncSession) -> str:
    """Idempotently seed rich demo profiles, Dual-Mode posts, hangouts, and chats."""
    existing = (await session.execute(select(User.id).limit(1))).scalar_one_or_none()
    if existing is not None:
        return DEMO_VIEWER_ID

    pw_hash = hash_password("roxa-demo-2026")
    now = datetime.now(timezone.utc)

    for p in DEMO_PERSONAS:
        session.add(
            User(
                id=p["id"],
                email=p["email"],
                handle=p["handle"],
                password_hash=pw_hash,
                created_at=now,
            )
        )
        session.add(
            Profile(
                user_id=p["id"],
                display_name=p["display_name"],
                age=p["age"],
                pronouns=p["pronouns"],
                city=p["city"],
                neighborhood=p["neighborhood"],
                avatar_url=p["avatar_url"],
                cover_gradient=p["cover_gradient"],
                bio=p["bio"],
                vibe_tags=[t.strip() for t in p["vibe_tags"]],
                vibe_prompts=p["vibe_prompts"],
                current_mode=p["current_mode"],
                looking_for=p["looking_for"],
                status_text=p["status_text"],
                is_verified=True,
                updated_at=now,
            )
        )

    posts = [
        VibePost(
            id="post_kbbq_hang",
            author_id="usr_maya",
            mode="both",
            kind="hangout",
            hangout_title="Late-Night KBBQ + Vinyl Listening Bar",
            location_name="Brothers Restaurant → Bar Part Time (Mission)",
            hangout_time="Tonight • 9:15 PM",
            max_spots=6,
            joined_user_ids=["usr_maya", "usr_alex", "usr_sora"],
            content="Grabbing a grill table for galbi + crispy seafood pancake, then sliding to Bar Part Time for natural wine and 70s Japanese disco records. Singles & social crew welcome — zero awkward networking energy.",
            vibe_tags=["Late-Night KBBQ", "Vinyl House", "Listening Bars"],
            reactions={"🔥": ["usr_alex", "usr_sora", "usr_marcus"], "🥂": ["usr_elena"]},
            created_at=now - timedelta(minutes=18),
        ),
        VibePost(
            id="post_elena_cinema",
            author_id="usr_elena",
            mode="dating",
            kind="voice_vibe",
            content="Have an extra ticket to the midnight 35mm Wong Kar-wai restoration at The Roxie tonight. Tell me your favorite rainy-night movie scene.",
            voice_transcript="Okay hot take: first dates across a loud cocktail table feel like job interviews, so I grabbed two seats for Chungking Express on 35mm at the Roxie tonight — espresso or wine on 18th Street right before?",
            vibe_tags=["35mm Cinema", "Natural Wine", "Slow-Burn Chemistry"],
            reactions={"✨": ["usr_alex", "usr_maya"], "❤️‍🔥": ["usr_julian"]},
            created_at=now - timedelta(minutes=34),
        ),
        VibePost(
            id="post_open_decks",
            author_id="usr_marcus",
            mode="social",
            kind="hangout",
            hangout_title="Saturday Open Decks + Espresso Tonics",
            location_name="Loft 415 Courtyard, SoMa",
            hangout_time="Saturday • 2:30 PM",
            max_spots=10,
            joined_user_ids=["usr_marcus", "usr_maya", "usr_julian", "usr_chloe"],
            content="Setting up two Technics 1200s + Pioneer mixer on the sunny roof deck. Bring a USB or 3 vinyl records (deep house / UKG / soul) or just pull up to hang and sip yuzu espresso tonics.",
            vibe_tags=["Open Decks", "Vinyl House", "Specialty Coffee"],
            reactions={"🔥": ["usr_alex", "usr_maya", "usr_julian"], "🎧": ["usr_sora"]},
            created_at=now - timedelta(hours=1, minutes=10),
        ),
        VibePost(
            id="post_sora_skate",
            author_id="usr_sora",
            mode="both",
            kind="hangout",
            hangout_title="Golden Gate Sunset Skate + Clement Dim Sum",
            location_name="6th Ave Skate Spot, Golden Gate Park",
            hangout_time="Sunday • 4:00 PM",
            max_spots=8,
            joined_user_ids=["usr_sora", "usr_chloe"],
            content="Bringing the portable speaker for city pop & Kaytranada edits at the skate oval, then raiding Good Luck Dim Sum before they close. Beginners on blades/quads totally welcome!",
            vibe_tags=["Roller Skating", "Live DJ Sets", "Dim Sum"],
            reactions={"✨": ["usr_alex", "usr_chloe"], "🔥": ["usr_maya"]},
            created_at=now - timedelta(hours=2),
        ),
        VibePost(
            id="post_maya_moment",
            author_id="usr_maya",
            mode="dating",
            kind="moment",
            content="Fresh batch of speckled black-clay espresso cups out of the kiln + new Masayoshi Takanaka pressing on the turntable. Looking for someone to test-drive morning pour-overs with.",
            media_url="https://images.unsplash.com/photo-1514228742587-6b1558fcca3d?w=900&auto=format&fit=crop&q=80",
            vibe_tags=["Ceramics", "Vinyl House", "Film Photography"],
            reactions={"❤️‍🔥": ["usr_alex"], "✨": ["usr_elena", "usr_chloe"]},
            created_at=now - timedelta(hours=3, minutes=15),
        ),
        VibePost(
            id="post_julian_climb",
            author_id="usr_julian",
            mode="social",
            kind="hangout",
            hangout_title="Dogpatch Boulders Session + Birria Tacos",
            location_name="Dogpatch Boulders → Tacos El Patrón",
            hangout_time="Tomorrow • 6:30 PM",
            max_spots=5,
            joined_user_ids=["usr_julian", "usr_alex"],
            content="New cave set just went up! Climbing for 90 mins (all grades welcome, I have guest pass) and hitting birria consomé tacos right after.",
            vibe_tags=["Bouldering", "Tacos", "Social Crew"],
            reactions={"🔥": ["usr_alex", "usr_marcus"]},
            created_at=now - timedelta(hours=4),
        ),
        VibePost(
            id="post_chloe_voice",
            author_id="usr_chloe",
            mode="dating",
            kind="voice_vibe",
            content="Pulled 18 experimental brown-butter yuzu croissants out of the test oven and need brutally honest taste-testers before I go dancing in the Mission.",
            voice_transcript="Fair warning: dating a pastry chef means showing up at 9pm with a warm box of brown-butter yuzu croissants and expecting you to come dance salsa for at least three songs after.",
            vibe_tags=["Pastry R&D", "Salsa Nights", "Mezcal Bars"],
            reactions={"❤️‍🔥": ["usr_alex", "usr_julian"], "🥂": ["usr_maya"]},
            created_at=now - timedelta(hours=5),
        ),
    ]
    session.add_all(posts)

    # Seed realistic active matches + initial messages for instant testing
    m1 = Match(
        id="mtch_alex_maya",
        user_a_id="usr_alex",
        user_b_id="usr_maya",
        mode="dating",
        status="matched",
        initiated_by="usr_maya",
        vector_score=0.94,
        compatibility_json={
            "vibe_score": 95,
            "headline": "High-craft analog souls with effortless late-night momentum",
            "summary": "You both live at the intersection of tactile craft (analog synths / ceramics), 35mm photography, vinyl house records, and unpretentious late-night KBBQ runs.",
            "shared_hooks": [
                {
                    "theme": "Vinyl & Listening Bars",
                    "evidence": "Both collect house/jazz-fusion pressings and frequent Mission listening bars.",
                },
                {
                    "theme": "Late-Night KBBQ Rituals",
                    "evidence": "Maya is hosting tonight's KBBQ + Bar Part Time run and Alex lists late-night KBBQ as a signature ritual.",
                },
                {
                    "theme": "35mm Film & Tactile Design",
                    "evidence": "Maya shoots on a Contax T2 & throws stoneware; Alex builds hardware synths & shoots film.",
                },
            ],
            "energy_dynamic": "Playful, low-ego creative spark where neither person stalls in endless texting.",
            "suggested_first_hangout": "Meet 30 minutes early before tonight's KBBQ table to dig crates on Valencia St.",
        },
        created_at=now - timedelta(hours=6),
    )
    m2 = Match(
        id="mtch_alex_elena",
        user_a_id="usr_alex",
        user_b_id="usr_elena",
        mode="dating",
        status="matched",
        initiated_by="usr_alex",
        vector_score=0.88,
        compatibility_json=None,
        created_at=now - timedelta(hours=3),
    )
    m3 = Match(
        id="mtch_alex_julian",
        user_a_id="usr_alex",
        user_b_id="usr_julian",
        mode="social",
        status="matched",
        initiated_by="usr_julian",
        vector_score=0.86,
        compatibility_json=None,
        created_at=now - timedelta(hours=8),
    )
    session.add_all([m1, m2, m3])

    session.add_all(
        [
            Message(
                id="msg_1",
                match_id="mtch_alex_maya",
                sender_id="usr_maya",
                content="Wait — hardware synths AND film photography? Please tell me you're bringing a record to Bar Part Time after KBBQ tonight.",
                is_ai_icebreaker=False,
                moderation_status="clean",
                created_at=now - timedelta(minutes=42),
            ),
            Message(
                id="msg_2",
                match_id="mtch_alex_maya",
                sender_id="usr_alex",
                content="Already packed a 1979 Tatsuro Yamashita 12-inch in my tote. Save me a seat by the grill?",
                is_ai_icebreaker=False,
                moderation_status="clean",
                created_at=now - timedelta(minutes=29),
            ),
            Message(
                id="msg_3",
                match_id="mtch_alex_elena",
                sender_id="usr_elena",
                content="Saw you debate A24 endings — does Chungking Express on 35mm tonight pass your vibe check?",
                is_ai_icebreaker=False,
                moderation_status="clean",
                created_at=now - timedelta(minutes=50),
            ),
            Message(
                id="msg_4",
                match_id="mtch_alex_julian",
                sender_id="usr_julian",
                content="Yo! Locked you in for Dogpatch Boulders tomorrow at 6:30. Ready to project the new cave set?",
                is_ai_icebreaker=False,
                moderation_status="clean",
                created_at=now - timedelta(hours=2),
            ),
        ]
    )
    await session.commit()
    return DEMO_VIEWER_ID
