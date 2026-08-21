"""Test script to validate appointment implementation imports"""

import sys
import traceback

def test_imports():
    """Test all appointment-related imports"""
    try:
        print("Testing appointment service import...")
        from app.services.appointment_service import AppointmentService
        print("✓ AppointmentService imported successfully")
        
        print("\nTesting appointment schema imports...")
        from app.schemas.appointment import (
            AppointmentCreate,
            AppointmentUpdate,
            AppointmentResponse,
            AppointmentListResponse,
        )
        print("✓ Appointment schemas imported successfully")
        
        print("\nTesting appointment API router import...")
        from app.api.v1 import appointments
        print("✓ Appointments router imported successfully")
        
        print("\nTesting API v1 router with appointments...")
        from app.api.v1 import api_router
        print("✓ API router with appointments imported successfully")
        
        print("\nTesting main app import...")
        from app.main import app
        print("✓ FastAPI app imported successfully")
        
        print("\n" + "="*60)
        print("ALL IMPORTS SUCCESSFUL!")
        print("="*60)
        return True
        
    except Exception as e:
        print(f"\n✗ Import failed: {e}")
        traceback.print_exc()
        return False

if __name__ == "__main__":
    success = test_imports()
    sys.exit(0 if success else 1)
