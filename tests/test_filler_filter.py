"""
Unit tests for the Filler Filter implementation.
Run with: pytest tests/test_filler_filter.py -v
"""

import sys
import os
# Add parent directory to path so we can import filler_filter
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import pytest
import asyncio
from unittest.mock import Mock, AsyncMock, patch
from datetime import datetime

# Now these imports will work:
from filler_filter import (
    FillerFilter,
    InterruptionHandler,
    InterruptionDecision,
    FillerDetectionResult,
    InterruptionType 
)


class TestFillerFilter:
    """Test suite for FillerFilter class"""
    
    @pytest.fixture
    def filter(self):
        """Create a standard filter instance for testing"""
        return FillerFilter(
            ignored_words=['uh', 'um', 'umm', 'hmm', 'haan'],
            confidence_threshold=0.6
        )
    
    def test_initialization(self, filter):
        """Test filter initializes with correct defaults"""
        assert len(filter.ignored_words) == 5
        assert 'uh' in filter.ignored_words
        assert filter.confidence_threshold == 0.6
        assert filter.enable_logging == True
    
    def test_classify_filler_only(self, filter):
        """Test classification of filler-only speech"""
        result = filter.classify_speech("uh", 0.8, agent_speaking=True)
        assert result == InterruptionType.FILLER
        
        result = filter.classify_speech("umm", 0.9, agent_speaking=True)
        assert result == InterruptionType.FILLER
        
        result = filter.classify_speech("hmm haan", 0.85, agent_speaking=True)
        assert result == InterruptionType.FILLER
    
    def test_classify_genuine_speech(self, filter):
        """Test classification of genuine interruptions"""
        result = filter.classify_speech("wait", 0.9, agent_speaking=True)
        assert result == InterruptionType.GENUINE
        
        result = filter.classify_speech("stop right there", 0.85, agent_speaking=True)
        assert result == InterruptionType.GENUINE
        
        result = filter.classify_speech("no not that one", 0.8, agent_speaking=True)
        assert result == InterruptionType.GENUINE
    
    def test_classify_mixed_speech(self, filter):
        """Test classification of mixed filler + genuine speech"""
        result = filter.classify_speech("umm okay stop", 0.8, agent_speaking=True)
        assert result == InterruptionType.MIXED
        
        result = filter.classify_speech("uh wait a second", 0.85, agent_speaking=True)
        assert result == InterruptionType.MIXED
        
        result = filter.classify_speech("hmm let me think about that", 0.9, agent_speaking=True)
        assert result == InterruptionType.MIXED
    
    def test_classify_low_confidence(self, filter):
        """Test classification of low confidence speech"""
        result = filter.classify_speech("hello", 0.3, agent_speaking=True)
        assert result == InterruptionType.UNCERTAIN
        
        result = filter.classify_speech("wait", 0.5, agent_speaking=True)
        assert result == InterruptionType.UNCERTAIN
    
    def test_classify_empty_text(self, filter):
        """Test classification of empty or whitespace text"""
        result = filter.classify_speech("", 0.9, agent_speaking=True)
        assert result == InterruptionType.FILLER
        
        result = filter.classify_speech("   ", 0.8, agent_speaking=True)
        assert result == InterruptionType.FILLER
    
    def test_case_insensitive_matching(self, filter):
        """Test that filler matching is case-insensitive"""
        result = filter.classify_speech("UH", 0.9, agent_speaking=True)
        assert result == InterruptionType.FILLER
        
        result = filter.classify_speech("Umm", 0.9, agent_speaking=True)
        assert result == InterruptionType.FILLER
        
        result = filter.classify_speech("HMM", 0.9, agent_speaking=True)
        assert result == InterruptionType.FILLER
    
    def test_should_interrupt_agent_not_speaking(self, filter):
        """Test that all speech is allowed when agent is not speaking"""
        # Filler should be allowed when agent not speaking
        assert filter.should_interrupt("uh", 0.8, agent_speaking=False) == True
        assert filter.should_interrupt("umm", 0.9, agent_speaking=False) == True
        
        # Genuine speech should be allowed
        assert filter.should_interrupt("hello", 0.9, agent_speaking=False) == True
    
    def test_should_interrupt_agent_speaking_filler(self, filter):
        """Test that fillers are blocked when agent is speaking"""
        assert filter.should_interrupt("uh", 0.8, agent_speaking=True) == False
        assert filter.should_interrupt("umm", 0.9, agent_speaking=True) == False
        assert filter.should_interrupt("hmm haan", 0.85, agent_speaking=True) == False
    
    def test_should_interrupt_agent_speaking_genuine(self, filter):
        """Test that genuine interruptions work when agent is speaking"""
        assert filter.should_interrupt("wait", 0.9, agent_speaking=True) == True
        assert filter.should_interrupt("stop", 0.85, agent_speaking=True) == True
        assert filter.should_interrupt("no not that", 0.8, agent_speaking=True) == True
    
    def test_should_interrupt_agent_speaking_mixed(self, filter):
        """Test that mixed speech interrupts when agent is speaking"""
        assert filter.should_interrupt("umm okay stop", 0.8, agent_speaking=True) == True
        assert filter.should_interrupt("uh wait", 0.85, agent_speaking=True) == True
    
    def test_should_interrupt_low_confidence(self, filter):
        """Test that low confidence speech is blocked"""
        assert filter.should_interrupt("hello", 0.3, agent_speaking=True) == False
        assert filter.should_interrupt("wait", 0.5, agent_speaking=True) == False
    
    @pytest.mark.asyncio
    async def test_update_ignored_words(self, filter):
        """Test dynamic update of ignored words"""
        await filter.update_ignored_words(['err', 'like'])
        
        assert len(filter.ignored_words) == 2
        assert 'err' in filter.ignored_words
        assert 'like' in filter.ignored_words
        assert 'uh' not in filter.ignored_words
    
    @pytest.mark.asyncio
    async def test_add_ignored_words(self, filter):
        """Test adding to ignored words list"""
        original_count = len(filter.ignored_words)
        await filter.add_ignored_words(['err', 'like'])
        
        assert len(filter.ignored_words) == original_count + 2
        assert 'err' in filter.ignored_words
        assert 'like' in filter.ignored_words
        assert 'uh' in filter.ignored_words  # Original words still present
    
    def test_word_boundary_matching(self, filter):
        """Test that fillers are matched at word boundaries"""
        # "humming" contains "hmm" but shouldn't match
        result = filter.classify_speech("I am humming", 0.9, agent_speaking=True)
        assert result == InterruptionType.GENUINE
        
        # "hmm" as standalone word should match
        result = filter.classify_speech("hmm okay", 0.9, agent_speaking=True)
        assert result == InterruptionType.MIXED


class TestRealWorldScenarios:
    """Test real-world conversation scenarios"""
    
    @pytest.fixture
    def filter(self):
        return FillerFilter()
    
    def test_scenario_user_filler_agent_speaking(self, filter):
        """Scenario: User says 'uh' while agent is speaking"""
        should_interrupt = filter.should_interrupt(
            text="uh",
            confidence=0.85,
            agent_speaking=True
        )
        assert should_interrupt == False
    
    def test_scenario_user_real_interruption(self, filter):
        """Scenario: User says 'wait one second' while agent is speaking"""
        should_interrupt = filter.should_interrupt(
            text="wait one second",
            confidence=0.88,
            agent_speaking=True
        )
        assert should_interrupt == True
    
    def test_scenario_user_filler_agent_quiet(self, filter):
        """Scenario: User says 'umm' when agent is quiet"""
        should_interrupt = filter.should_interrupt(
            text="umm",
            confidence=0.82,
            agent_speaking=False
        )
        assert should_interrupt == True
    
    def test_scenario_mixed_command(self, filter):
        """Scenario: User says 'umm okay stop' while agent is speaking"""
        should_interrupt = filter.should_interrupt(
            text="umm okay stop",
            confidence=0.86,
            agent_speaking=True
        )
        assert should_interrupt == True
    
    def test_scenario_background_murmur(self, filter):
        """Scenario: Low confidence background 'hmm yeah'"""
        should_interrupt = filter.should_interrupt(
            text="hmm yeah",
            confidence=0.4,
            agent_speaking=True
        )
        assert should_interrupt == False
    
    def test_scenario_rapid_fillers(self, filter):
        """Scenario: Multiple fillers in sequence"""
        texts = ["uh", "umm", "hmm"]
        for text in texts:
            should_interrupt = filter.should_interrupt(
                text=text,
                confidence=0.8,
                agent_speaking=True
            )
            assert should_interrupt == False
    
    def test_scenario_interrupted_then_genuine(self, filter):
        """Scenario: Filler followed by genuine interruption"""
        # First filler - should be blocked
        result1 = filter.should_interrupt("uh", 0.8, agent_speaking=True)
        assert result1 == False
        
        # Then genuine - should interrupt
        result2 = filter.should_interrupt("actually wait", 0.9, agent_speaking=True)
        assert result2 == True


class TestEdgeCases:
    """Test edge cases and error conditions"""
    
    @pytest.fixture
    def filter(self):
        return FillerFilter()
    
    def test_very_long_text(self, filter):
        """Test handling of very long text"""
        long_text = "umm " + "hello " * 100 + "wait"
        result = filter.classify_speech(long_text, 0.9, agent_speaking=True)
        # Should detect as mixed (has both fillers and genuine words)
        assert result == InterruptionType.MIXED
    
    def test_special_characters(self, filter):
        """Test handling of special characters"""
        result = filter.classify_speech("wait!!!", 0.9, agent_speaking=True)
        assert result == InterruptionType.GENUINE
        
        result = filter.classify_speech("umm...", 0.9, agent_speaking=True)
        assert result == InterruptionType.FILLER
    
    def test_multiple_spaces(self, filter):
        """Test handling of irregular spacing"""
        result = filter.classify_speech("umm    wait", 0.9, agent_speaking=True)
        assert result == InterruptionType.MIXED
    
    def test_numbers_in_text(self, filter):
        """Test handling of numbers"""
        result = filter.classify_speech("wait 5 seconds", 0.9, agent_speaking=True)
        assert result == InterruptionType.GENUINE
    
    def test_confidence_boundary_values(self, filter):
        """Test confidence at boundary values"""
        # Exactly at threshold (0.6)
        result = filter.should_interrupt("hello", 0.6, agent_speaking=True)
        assert result == True
        
        # Just below threshold
        result = filter.should_interrupt("hello", 0.59, agent_speaking=True)
        assert result == False
        
        # Just above threshold
        result = filter.should_interrupt("hello", 0.61, agent_speaking=True)
        assert result == True
    
    def test_only_punctuation(self, filter):
        """Test handling of only punctuation"""
        result = filter.classify_speech("...", 0.9, agent_speaking=True)
        assert result == InterruptionType.FILLER


class TestMultiLanguageSupport:
    """Test multi-language filler detection"""
    
    def test_hindi_fillers(self):
        """Test Hindi filler words"""
        filter = FillerFilter(ignored_words=['haan', 'haa', 'aah'])
        
        result = filter.classify_speech("haan", 0.9, agent_speaking=True)
        assert result == InterruptionType.FILLER
        
        result = filter.classify_speech("haa", 0.9, agent_speaking=True)
        assert result == InterruptionType.FILLER
    
    def test_mixed_language(self):
        """Test mixed language fillers"""
        filter = FillerFilter(
            ignored_words=['uh', 'um', 'haan', 'haa']
        )
        
        # English + Hindi filler
        result = filter.classify_speech("uh haan", 0.9, agent_speaking=True)
        assert result == InterruptionType.FILLER
        
        # Filler + English word
        result = filter.classify_speech("haan wait", 0.9, agent_speaking=True)
        assert result == InterruptionType.MIXED


class TestStatistics:
    """Test interruption statistics tracking"""
    
    @pytest.mark.asyncio
    async def test_statistics_collection(self):
        """Test that statistics are correctly collected"""
        from unittest.mock import Mock
        
        filter = FillerFilter()
        agent_mock = Mock()
        handler = InterruptionHandler(agent_mock, filter)
        
        # Simulate various interruptions
        await handler.handle_user_speech("uh", 0.8, 1.0)
        await handler.handle_user_speech("wait", 0.9, 2.0)
        await handler.handle_user_speech("umm okay", 0.85, 3.0)
        await handler.handle_user_speech("hello", 0.4, 4.0)
        
        stats = handler.get_interruption_stats()
        assert stats['total'] == 4
        assert stats['filler'] >= 1
        assert stats['genuine'] >= 1
        assert stats['mixed'] >= 1
        assert stats['uncertain'] >= 1


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
