"""
Working integration of the Filler Filter with LiveKit Agent.
This is a simplified version that works with the LiveKit CLI.
"""

import asyncio
import logging
from livekit.agents import (
    AutoSubscribe,
    JobContext,
    WorkerOptions,
    cli,
    llm,
)
from livekit.plugins import openai, deepgram, cartesia, silero
import os
from dotenv import load_dotenv

# Import our filler filter
from filler_filter import FillerFilter, InterruptionHandler

# Load environment variables
load_dotenv()

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


async def entrypoint(ctx: JobContext):
    """
    Main entrypoint for the agent with filler filtering.
    """
    logger.info("🚀 Starting Enhanced Voice Assistant with Filler Filter")
    
    # Load filler words from environment
    filler_words_str = os.getenv('FILLER_WORDS', 'uh,um,umm,hmm,haan')
    filler_words = [w.strip() for w in filler_words_str.split(',')]
    confidence_threshold = float(os.getenv('CONFIDENCE_THRESHOLD', '0.6'))
    
    # Create filler filter
    filler_filter = FillerFilter(
        ignored_words=filler_words,
        confidence_threshold=confidence_threshold,
        enable_logging=True
    )
    
    logger.info(f"📝 Filler words: {filler_words}")
    logger.info(f"🎯 Confidence threshold: {confidence_threshold}")
    
    # Connect to the room
    await ctx.connect(auto_subscribe=AutoSubscribe.AUDIO_ONLY)
    logger.info(f"✅ Connected to room: {ctx.room.name}")
    
    # Create initial chat context
    initial_ctx = llm.ChatContext().append(
        role="system",
        text=(
            "You are a helpful and friendly voice assistant. "
            "Respond naturally and conversationally. "
            "Keep your responses concise but informative. "
            "You can handle interruptions gracefully."
        ),
    )
    
    # Create the VoiceAssistant with all components
    try:
        from livekit.agents import VoiceAssistant
        
        assistant = VoiceAssistant(
            vad=silero.VAD.load(),
            stt=deepgram.STT(),
            llm=openai.LLM(),
            tts=cartesia.TTS(),
            chat_ctx=initial_ctx,
        )
        
        # Track agent speaking state
        agent_speaking = {"is_speaking": False}
        
        # Create interruption handler
        interruption_handler = InterruptionHandler(
            agent=assistant,
            filler_filter=filler_filter
        )
        
        # Hook into agent speech events
        @assistant.on("agent_started_speaking")
        def on_agent_start():
            agent_speaking["is_speaking"] = True
            logger.debug("🔊 Agent started speaking")
        
        @assistant.on("agent_stopped_speaking")
        def on_agent_stop():
            agent_speaking["is_speaking"] = False
            logger.debug("🔇 Agent stopped speaking")
        
        # Intercept user speech for filler filtering
        original_handler = assistant._on_user_speech_committed
        
        async def filtered_speech_handler(event):
            """Filter user speech through filler detection"""
            if hasattr(event, 'alternatives') and event.alternatives:
                text = event.alternatives[0].text
                confidence = getattr(event.alternatives[0], 'confidence', 1.0)
            else:
                text = getattr(event, 'text', '')
                confidence = getattr(event, 'confidence', 1.0)
            
            # Check if this should interrupt
            should_interrupt = await interruption_handler.handle_user_speech(
                text=text,
                confidence=confidence,
                timestamp=getattr(event, 'end_time', 0)
            )
            
            if should_interrupt:
                logger.info(f"✅ Allowing: '{text}' (confidence: {confidence:.2f})")
                await original_handler(event)
            else:
                if agent_speaking["is_speaking"]:
                    logger.info(f"🚫 Suppressed filler: '{text}' (agent speaking)")
                else:
                    logger.info(f"📝 Registering: '{text}'")
                    await original_handler(event)
        
        # Replace the handler
        assistant._on_user_speech_committed = filtered_speech_handler
        
        # Start the assistant
        assistant.start(ctx.room)
        logger.info("🎙️ Agent is ready and listening!")
        
        # Greet the first participant
        await asyncio.sleep(1)
        await assistant.say("Hello! I'm your voice assistant with intelligent filler filtering. How can I help you today?")
        
        # Log statistics when done
        @ctx.on("disconnect")
        async def on_disconnect():
            stats = interruption_handler.get_interruption_stats()
            logger.info(f"📊 Session Statistics: {stats}")
        
    except Exception as e:
        logger.error(f"❌ Error creating assistant: {e}")
        raise


if __name__ == "__main__":
    # Run the worker with CLI
    cli.run_app(
        WorkerOptions(
            entrypoint_fnc=entrypoint,
        )
    )
