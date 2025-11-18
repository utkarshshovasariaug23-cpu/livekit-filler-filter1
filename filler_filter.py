"""
LiveKit Intelligent Filler Filter
An extension layer for LiveKit Agents that filters filler words during agent speech
while preserving genuine user interruptions.
"""

import asyncio
import logging
from typing import List, Set, Optional, Callable,Any
from dataclasses import dataclass
from enum import Enum
import re
from livekit import agents, rtc
from datetime import datetime

from dataclasses import dataclass
from enum import Enum

class InterruptionType(Enum):
    """Types of interruption classification."""
    FILLER = "filler"
    GENUINE = "genuine"
    MIXED = "mixed"
    UNCERTAIN = "uncertain"

@dataclass
class InterruptionDecision:
    """Represents a decision about whether to interrupt the agent."""
    should_interrupt: bool
    reason: str
    confidence: float
    text: str
    timestamp: datetime = None
    
    def __post_init__(self):
        if self.timestamp is None:
            self.timestamp = datetime.now()
logger = logging.getLogger(__name__)

@dataclass
class FillerDetectionResult:
    """Result of filler word detection."""
    is_filler: bool
    confidence: float
    matched_patterns: List[str]
    text: str
    context: str = ""
    timestamp: datetime = None
    
    def __post_init__(self):
        if self.timestamp is None:
            self.timestamp = datetime.now()


class InterruptionType(Enum):
    """Classification of user speech events"""
    FILLER = "filler"
    GENUINE = "genuine"
    MIXED = "mixed"
    UNCERTAIN = "uncertain"


@dataclass
class InterruptionEvent:
    """Represents a user speech interruption event"""
    text: str
    interruption_type: InterruptionType
    confidence: float
    timestamp: float
    agent_speaking: bool


class FillerFilter:
    """
    Intelligent filler word filter that distinguishes between
    filler words and genuine interruptions.
    """
    
    def __init__(
        self,
        ignored_words: Optional[List[str]] = None,
        confidence_threshold: float = 0.6,
        enable_logging: bool = True
    ):
        """
        Initialize the filler filter.
        
        Args:
            ignored_words: List of filler words to ignore when agent is speaking
            confidence_threshold: Minimum ASR confidence to consider valid speech
            enable_logging: Whether to log interruption events
        """
        # Default filler words (English + Hindi common fillers)
        self.ignored_words: Set[str] = set(ignored_words or [
            'uh', 'um', 'umm', 'uhh', 'hmm', 'hmmm', 'mhmm', 
            'haan', 'haa', 'aah', 'err', 'ah', 'oh'
        ])
        
        self.confidence_threshold = confidence_threshold
        self.enable_logging = enable_logging
        self._lock = asyncio.Lock()
        
        # Compile regex for efficient matching
        self._update_pattern()
        
    def _update_pattern(self):
        """Update regex pattern based on current ignored words"""
        # Create case-insensitive word boundary pattern
        pattern = r'\b(' + '|'.join(re.escape(word) for word in self.ignored_words) + r')\b'
        self.filler_pattern = re.compile(pattern, re.IGNORECASE)
    
    async def update_ignored_words(self, words: List[str]):
        """
        Dynamically update the list of ignored filler words.
        Thread-safe for runtime updates.
        """
        async with self._lock:
            self.ignored_words = set(words)
            self._update_pattern()
            logger.info(f"Updated ignored words: {self.ignored_words}")
    
    async def add_ignored_words(self, words: List[str]):
        """Add words to the ignored list"""
        async with self._lock:
            self.ignored_words.update(words)
            self._update_pattern()
            logger.info(f"Added ignored words: {words}")
    
    def classify_speech(
        self, 
        text: str, 
        confidence: float,
        agent_speaking: bool
    ) -> InterruptionType:
        """
        Classify user speech as filler, genuine, or mixed.
        
        Args:
            text: Transcribed user speech
            confidence: ASR confidence score (0.0 to 1.0)
            agent_speaking: Whether agent is currently speaking
            
        Returns:
            InterruptionType classification
        """
        if not text or not text.strip():
            return InterruptionType.FILLER
        
        # Low confidence speech treated as uncertain
        if confidence < self.confidence_threshold:
            return InterruptionType.UNCERTAIN
        
        # Normalize text
        normalized = text.strip().lower()
        
        # Find all filler words in the text
        fillers = self.filler_pattern.findall(normalized)
        
        # Remove all filler words to see what remains
        cleaned = self.filler_pattern.sub('', normalized).strip()
        
        # Remove punctuation and whitespace to check for real content
        import string
        cleaned_no_punct = cleaned.translate(str.maketrans('', '', string.punctuation + ' \t\n')).strip()
        
        # Classification logic
        if not cleaned_no_punct:
            # Only filler words and/or punctuation present
            return InterruptionType.FILLER
        elif fillers and len(cleaned_no_punct) > 0:
            # Mix of fillers and meaningful words
            return InterruptionType.MIXED
        else:
            # No fillers, genuine speech
            return InterruptionType.GENUINE

    def should_interrupt(
        self,
        text: str,
        confidence: float,
        agent_speaking: bool
    ) -> bool:
        """
        Determine if the agent should be interrupted.
        
        Core decision logic:
        - If agent NOT speaking: Always allow (register as user speech)
        - If agent IS speaking: Only interrupt for genuine/mixed speech
        - Low confidence or filler-only: Don't interrupt
        
        Args:
            text: Transcribed user speech
            confidence: ASR confidence score
            agent_speaking: Whether agent is currently speaking
            
        Returns:
            True if agent should be interrupted, False otherwise
        """
        classification = self.classify_speech(text, confidence, agent_speaking)
        
        # If agent is not speaking, always register as valid user speech
        if not agent_speaking:
            return True
        
        # Agent is speaking - decide based on classification
        should_stop = classification in [
            InterruptionType.GENUINE, 
            InterruptionType.MIXED
        ]
        
        # Log the decision
        if self.enable_logging:
            action = "INTERRUPT" if should_stop else "IGNORE"
            logger.info(
                f"[{action}] Text: '{text}' | "
                f"Type: {classification.value} | "
                f"Confidence: {confidence:.2f} | "
                f"Agent Speaking: {agent_speaking}"
            )
        
        return should_stop


class InterruptionHandler:
    """
    Handler that integrates with LiveKit agent event loop to manage interruptions.
    """
    
    def __init__(
        self,
        agent,  # Remove the type hint for now
        filler_filter: FillerFilter,
        log_decisions: bool = True
    ):
        """
        Initialize interruption handler.
        
        Args:
            agent: LiveKit VoiceAssistant instance
            filler_filter: Optional custom FillerFilter instance
            ignored_words: List of filler words (if filler_filter not provided)
        """
        self.agent = agent
        self.filler_filter = filler_filter or FillerFilter(ignored_words)
        self._agent_speaking = False
        self._interruption_events: List[InterruptionEvent] = []
        
    async def setup(self):
        """Setup event listeners for the LiveKit agent"""
        # Listen to agent state changes
        self.agent.on("agent_speech_started", self._on_agent_speech_started)
        self.agent.on("agent_speech_stopped", self._on_agent_speech_stopped)
        
        logger.info("Interruption handler initialized")
    
    def _on_agent_speech_started(self):
        """Callback when agent starts speaking"""
        self._agent_speaking = True
        logger.debug("Agent started speaking")
    
    def _on_agent_speech_stopped(self):
        """Callback when agent stops speaking"""
        self._agent_speaking = False
        logger.debug("Agent stopped speaking")
    
    async def handle_user_speech(
        self,
        text: str,
        confidence: float,
        timestamp: float
    ) -> bool:
        """
        Process user speech and decide whether to interrupt agent.
        
        This is the main entry point called from transcription events.
        
        Args:
            text: Transcribed user speech
            confidence: ASR confidence score
            timestamp: Event timestamp
            
        Returns:
            True if interruption should proceed, False to suppress it
        """
        should_interrupt = self.filler_filter.should_interrupt(
            text, 
            confidence, 
            self._agent_speaking
        )
        
        # Log the event
        classification = self.filler_filter.classify_speech(
            text, confidence, self._agent_speaking
        )
        
        event = InterruptionEvent(
            text=text,
            interruption_type=classification,
            confidence=confidence,
            timestamp=timestamp,
            agent_speaking=self._agent_speaking
        )
        
        self._interruption_events.append(event)
        
        return should_interrupt
    
    def get_interruption_stats(self) -> dict:
        """Get statistics about interruption events"""
        total = len(self._interruption_events)
        if total == 0:
            return {"total": 0}
        
        stats = {
            "total": total,
            "filler": sum(1 for e in self._interruption_events 
                         if e.interruption_type == InterruptionType.FILLER),
            "genuine": sum(1 for e in self._interruption_events 
                          if e.interruption_type == InterruptionType.GENUINE),
            "mixed": sum(1 for e in self._interruption_events 
                        if e.interruption_type == InterruptionType.MIXED),
            "uncertain": sum(1 for e in self._interruption_events 
                           if e.interruption_type == InterruptionType.UNCERTAIN),
        }
        
        return stats


# Example integration with LiveKit agent
async def create_agent_with_filler_filter(
    ignored_words: Optional[List[str]] = None
) -> Any:
    """
    Factory function to create a LiveKit agent with filler filtering enabled.
    
    Args:
        ignored_words: Custom list of filler words to ignore
        
    Returns:
        Configured VoiceAssistant instance
    """
    # Create the base agent (customize as needed)
    agent = agents.VoiceAssistant(
        vad=agents.VAD.load(),
        stt=agents.STT.load(),
        llm=agents.LLM.load(),
        tts=agents.TTS.load()
    )
    
    # Attach interruption handler
    handler = InterruptionHandler(agent, ignored_words=ignored_words)
    await handler.setup()
    
    # Monkey-patch or wrap the transcription callback
    original_on_transcript = agent._on_transcript
    
    async def filtered_on_transcript(event):
        """Wrapped transcript handler with filler filtering"""
        should_proceed = await handler.handle_user_speech(
            text=event.text,
            confidence=event.confidence,
            timestamp=event.timestamp
        )
        
        if should_proceed:
            # Allow the interruption to proceed
            await original_on_transcript(event)
        else:
            # Suppress the interruption
            logger.debug(f"Suppressed filler interruption: '{event.text}'")
    
    agent._on_transcript = filtered_on_transcript
    
    return agent, handler


# Configuration loader from environment
def load_config_from_env():
    """Load filler filter configuration from environment variables"""
    import os
    
    ignored_words = os.getenv('FILLER_WORDS', 'uh,um,umm,hmm,haan').split(',')
    confidence_threshold = float(os.getenv('CONFIDENCE_THRESHOLD', '0.6'))
    
    return {
        'ignored_words': [w.strip() for w in ignored_words],
        'confidence_threshold': confidence_threshold
    }
