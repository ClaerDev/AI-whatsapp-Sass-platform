"""Validation script for Task 15.1 - Conversation State Management

This script validates the conversation state management implementation by:
1. Checking that all required imports work correctly
2. Validating ConversationState TypedDict structure
3. Testing state creation and update functions
4. Verifying helper functions
"""

import sys
import uuid
from datetime import datetime

print("=" * 70)
print("Task 15.1 Validation: Conversation State Management")
print("=" * 70)
print()

# Test 1: Import all required modules
print("Test 1: Importing modules...")
try:
    from app.agents.state import (
        ConversationState,
        create_initial_state,
        update_conversation_state,
        get_recent_messages,
        get_customer_messages,
        should_trigger_handover,
        format_state_summary,
        load_state_from_conversation,
        save_state_to_conversation,
    )
    from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
    print("✓ All imports successful")
except Exception as e:
    print(f"✗ Import failed: {e}")
    sys.exit(1)

print()

# Test 2: Create initial state
print("Test 2: Creating initial state...")
try:
    tenant_id = uuid.uuid4()
    conversation_id = uuid.uuid4()
    customer_phone = "+1234567890"
    
    state = create_initial_state(
        tenant_id=tenant_id,
        conversation_id=conversation_id,
        customer_phone=customer_phone,
        initial_message="Hello, I need help",
    )
    
    assert state["tenant_id"] == str(tenant_id)
    assert state["conversation_id"] == str(conversation_id)
    assert state["customer_phone"] == customer_phone
    assert len(state["messages"]) == 1
    assert isinstance(state["messages"][0], HumanMessage)
    assert state["current_intent"] is None
    assert state["extracted_info"] == {}
    assert state["knowledge_context"] == []
    assert state["requires_handover"] is False
    assert state["workflow_type"] == "qa"
    assert state["consecutive_low_confidence"] == 0
    assert state["metadata"] == {}
    
    # Validate timestamp
    timestamp = datetime.fromisoformat(state["last_updated_at"])
    assert isinstance(timestamp, datetime)
    
    print("✓ Initial state created successfully")
except Exception as e:
    print(f"✗ Initial state creation failed: {e}")
    sys.exit(1)

print()

# Test 3: Update conversation state
print("Test 3: Updating conversation state...")
try:
    # Add a new message
    updated_state = update_conversation_state(
        state=state,
        new_message=AIMessage(content="How can I help you?"),
        intent="greeting",
        extracted_info={"customer_name": "John"},
    )
    
    assert len(updated_state["messages"]) == 2
    assert isinstance(updated_state["messages"][1], AIMessage)
    assert updated_state["current_intent"] == "greeting"
    assert updated_state["extracted_info"]["customer_name"] == "John"
    
    # Original state should be unchanged
    assert len(state["messages"]) == 1
    
    print("✓ State updated successfully")
except Exception as e:
    print(f"✗ State update failed: {e}")
    sys.exit(1)

print()

# Test 4: Test helper functions
print("Test 4: Testing helper functions...")
try:
    # Add more messages
    test_state = updated_state
    for i in range(5):
        test_state = update_conversation_state(
            test_state,
            new_message=HumanMessage(content=f"Customer message {i}"),
        )
        test_state = update_conversation_state(
            test_state,
            new_message=AIMessage(content=f"AI response {i}"),
        )
    
    # Test get_recent_messages
    recent = get_recent_messages(test_state, count=3)
    assert len(recent) == 3
    print(f"  ✓ get_recent_messages: Retrieved {len(recent)} messages")
    
    # Test get_customer_messages
    customer_msgs = get_customer_messages(test_state)
    assert len(customer_msgs) == 6  # Initial + 5 customer messages
    assert all(isinstance(msg, HumanMessage) for msg in customer_msgs)
    print(f"  ✓ get_customer_messages: Found {len(customer_msgs)} customer messages")
    
    # Test handover detection
    handover_state = update_conversation_state(
        test_state,
        requires_handover=True,
    )
    assert should_trigger_handover(handover_state) is True
    print("  ✓ should_trigger_handover: Correctly detected handover trigger")
    
    # Test format_state_summary
    summary = format_state_summary(test_state)
    assert state["tenant_id"] in summary
    assert state["customer_phone"] in summary
    print("  ✓ format_state_summary: Generated valid summary")
    
except Exception as e:
    print(f"✗ Helper function test failed: {e}")
    sys.exit(1)

print()

# Test 5: Test low confidence tracking
print("Test 5: Testing low confidence tracking...")
try:
    lc_state = create_initial_state(
        tenant_id=uuid.uuid4(),
        conversation_id=uuid.uuid4(),
        customer_phone="+1234567890",
    )
    
    assert lc_state["consecutive_low_confidence"] == 0
    
    # Increment low confidence
    lc_state = update_conversation_state(
        lc_state,
        increment_low_confidence=True,
    )
    assert lc_state["consecutive_low_confidence"] == 1
    
    lc_state = update_conversation_state(
        lc_state,
        increment_low_confidence=True,
    )
    assert lc_state["consecutive_low_confidence"] == 2
    
    # Reset low confidence
    lc_state = update_conversation_state(
        lc_state,
        reset_low_confidence=True,
    )
    assert lc_state["consecutive_low_confidence"] == 0
    
    print("✓ Low confidence tracking works correctly")
except Exception as e:
    print(f"✗ Low confidence tracking failed: {e}")
    sys.exit(1)

print()

# Test 6: Test handover triggers
print("Test 6: Testing handover triggers...")
try:
    # Test explicit handover flag
    state1 = create_initial_state(uuid.uuid4(), uuid.uuid4(), "+1234567890")
    state1 = update_conversation_state(state1, requires_handover=True)
    assert should_trigger_handover(state1) is True
    print("  ✓ Explicit handover flag trigger")
    
    # Test low confidence threshold
    state2 = create_initial_state(uuid.uuid4(), uuid.uuid4(), "+1234567890")
    state2["consecutive_low_confidence"] = 3
    assert should_trigger_handover(state2) is True
    print("  ✓ Low confidence threshold trigger")
    
    # Test complex intent
    state3 = create_initial_state(uuid.uuid4(), uuid.uuid4(), "+1234567890")
    state3 = update_conversation_state(state3, intent="complaint")
    assert should_trigger_handover(state3) is True
    print("  ✓ Complex intent trigger")
    
    # Test no handover on normal state
    state4 = create_initial_state(uuid.uuid4(), uuid.uuid4(), "+1234567890")
    state4 = update_conversation_state(state4, intent="question")
    state4["consecutive_low_confidence"] = 1
    assert should_trigger_handover(state4) is False
    print("  ✓ No handover on normal state")
    
except Exception as e:
    print(f"✗ Handover trigger test failed: {e}")
    sys.exit(1)

print()

# Test 7: Test metadata updates
print("Test 7: Testing metadata updates...")
try:
    meta_state = create_initial_state(uuid.uuid4(), uuid.uuid4(), "+1234567890")
    meta_state["metadata"] = {"key1": "value1"}
    
    meta_state = update_conversation_state(
        meta_state,
        metadata_updates={"key2": "value2", "key3": "value3"},
    )
    
    assert meta_state["metadata"]["key1"] == "value1"
    assert meta_state["metadata"]["key2"] == "value2"
    assert meta_state["metadata"]["key3"] == "value3"
    
    print("✓ Metadata updates work correctly")
except Exception as e:
    print(f"✗ Metadata update test failed: {e}")
    sys.exit(1)

print()

# Test 8: Test knowledge context handling
print("Test 8: Testing knowledge context handling...")
try:
    kb_state = create_initial_state(uuid.uuid4(), uuid.uuid4(), "+1234567890")
    
    knowledge_chunks = [
        "Business hours: Monday-Friday 9AM-5PM",
        "We offer three service packages: Basic, Premium, Enterprise",
        "Contact us at support@example.com",
    ]
    
    kb_state = update_conversation_state(
        kb_state,
        knowledge_context=knowledge_chunks,
    )
    
    assert len(kb_state["knowledge_context"]) == 3
    assert kb_state["knowledge_context"] == knowledge_chunks
    
    print("✓ Knowledge context handling works correctly")
except Exception as e:
    print(f"✗ Knowledge context test failed: {e}")
    sys.exit(1)

print()

# Test 9: Test workflow type handling
print("Test 9: Testing workflow type handling...")
try:
    wf_state = create_initial_state(uuid.uuid4(), uuid.uuid4(), "+1234567890")
    
    assert wf_state["workflow_type"] == "qa"
    
    wf_state = update_conversation_state(
        wf_state,
        workflow_type="lead_qualification",
    )
    
    assert wf_state["workflow_type"] == "lead_qualification"
    
    wf_state = update_conversation_state(
        wf_state,
        workflow_type="appointment_booking",
    )
    
    assert wf_state["workflow_type"] == "appointment_booking"
    
    print("✓ Workflow type handling works correctly")
except Exception as e:
    print(f"✗ Workflow type test failed: {e}")
    sys.exit(1)

print()

# Summary
print("=" * 70)
print("✓ All validation tests passed!")
print("=" * 70)
print()
print("Conversation state management implementation is complete and functional.")
print()
print("Implementation includes:")
print("  • ConversationState TypedDict with all required fields")
print("  • create_initial_state() for new conversations")
print("  • load_state_from_conversation() for database initialization")
print("  • save_state_to_conversation() for persistence")
print("  • update_conversation_state() for state updates")
print("  • Helper functions for message retrieval and handover detection")
print()

sys.exit(0)
