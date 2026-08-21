"""
Demo script for Knowledge Search API (Task 8.2)

This script demonstrates how the knowledge search API would be used
in practice to retrieve relevant information for AI context injection.

Note: This is a demonstration of the API structure. Actual execution
requires a running server with authentication and populated knowledge base.
"""

import asyncio
from typing import Dict, Any


class KnowledgeSearchDemo:
    """Demonstration of knowledge search API usage"""

    def __init__(self, base_url: str = "http://localhost:8000", jwt_token: str = "your_jwt_token"):
        self.base_url = base_url
        self.jwt_token = jwt_token

    def demo_basic_search(self) -> Dict[str, Any]:
        """
        Demonstrate basic knowledge search request.
        
        This would be used when the AI agent receives a customer query
        and needs to find relevant information from the business knowledge base.
        """
        request = {
            "query": "What are your pricing plans?",
        }
        
        print("=" * 80)
        print("Demo 1: Basic Knowledge Search")
        print("=" * 80)
        print("\nScenario: Customer asks about pricing")
        print(f"Query: {request['query']}")
        print("\nRequest:")
        print(f"POST {self.base_url}/api/v1/knowledge/search")
        print(f"Authorization: Bearer {self.jwt_token[:20]}...")
        print(f"Body: {request}")
        print("\nExpected Response:")
        print("""{
  "results": [
    {
      "chunk_text": "Pricing starts at $99/month for Basic plan...",
      "similarity_score": 0.92,
      "document_title": "Pricing Information",
      "document_id": "uuid-here",
      "chunk_index": 0,
      "metadata": {"section": "pricing"}
    },
    {
      "chunk_text": "Professional plan includes all features...",
      "similarity_score": 0.85,
      "document_title": "Service Plans",
      "document_id": "uuid-here",
      "chunk_index": 2,
      "metadata": {"section": "plans"}
    }
  ],
  "query": "What are your pricing plans?",
  "total_results": 2,
  "formatted_context": "=== Relevant Knowledge ===\\n\\n[1] Source: Pricing Information (relevance: 0.92)\\nPricing starts at $99/month for Basic plan...\\n\\n[2] Source: Service Plans (relevance: 0.85)\\nProfessional plan includes all features...\\n"
}""")
        
        print("\n✓ The AI agent would then inject the formatted_context into its prompt")
        print()

    def demo_custom_parameters(self) -> Dict[str, Any]:
        """
        Demonstrate search with custom parameters.
        
        This shows how to fine-tune the search results for specific use cases.
        """
        request = {
            "query": "How do I schedule an appointment?",
            "top_k": 3,
            "similarity_threshold": 0.85,
        }
        
        print("=" * 80)
        print("Demo 2: Search with Custom Parameters")
        print("=" * 80)
        print("\nScenario: Customer asks about booking process")
        print(f"Query: {request['query']}")
        print(f"Parameters: top_k={request['top_k']}, similarity_threshold={request['similarity_threshold']}")
        print("\nRequest:")
        print(f"POST {self.base_url}/api/v1/knowledge/search")
        print(f"Body: {request}")
        print("\nExpected Response:")
        print("""{
  "results": [
    {
      "chunk_text": "You can schedule appointments online through our booking portal...",
      "similarity_score": 0.95,
      "document_title": "Appointment Guide",
      "document_id": "uuid-here",
      "chunk_index": 0,
      "metadata": {}
    }
  ],
  "query": "How do I schedule an appointment?",
  "total_results": 1,
  "formatted_context": "=== Relevant Knowledge ===\\n\\n[1] Source: Appointment Guide (relevance: 0.95)\\nYou can schedule appointments online through our booking portal...\\n"
}""")
        
        print("\n✓ Only results with similarity >= 0.85 are returned")
        print("✓ Maximum of 3 results even if more matches exist")
        print()

    def demo_empty_results(self) -> Dict[str, Any]:
        """
        Demonstrate handling of queries with no matching knowledge.
        
        This is important for graceful degradation when the knowledge base
        doesn't contain information relevant to the customer's query.
        """
        request = {
            "query": "Do you offer spaceship repairs?",
        }
        
        print("=" * 80)
        print("Demo 3: Handling Empty Results (Requirement 5.6)")
        print("=" * 80)
        print("\nScenario: Customer asks about service not in knowledge base")
        print(f"Query: {request['query']}")
        print("\nRequest:")
        print(f"POST {self.base_url}/api/v1/knowledge/search")
        print(f"Body: {request}")
        print("\nExpected Response:")
        print("""{
  "results": [],
  "query": "Do you offer spaceship repairs?",
  "total_results": 0,
  "formatted_context": ""
}""")
        
        print("\n✓ HTTP 200 OK (success, not an error)")
        print("✓ Empty results array, not null")
        print("✓ Empty formatted_context string")
        print("✓ AI agent can detect empty results and respond appropriately")
        print("   (e.g., 'I don't have information about that, let me connect you with a human')")
        print()

    def demo_ai_context_injection(self) -> Dict[str, Any]:
        """
        Demonstrate how formatted context is used in AI prompts.
        
        This shows the complete workflow from search to AI response generation.
        """
        print("=" * 80)
        print("Demo 4: AI Context Injection (Requirement 5.7)")
        print("=" * 80)
        print("\nComplete workflow from customer query to AI response:")
        print()
        
        print("Step 1: Customer sends message")
        print('  Customer: "What services do you offer?"')
        print()
        
        print("Step 2: AI agent searches knowledge base")
        print('  API Call: POST /api/v1/knowledge/search')
        print('  Body: {"query": "What services do you offer?"}')
        print()
        
        print("Step 3: Knowledge base returns formatted context")
        formatted_context = """=== Relevant Knowledge ===

[1] Source: Services Overview (relevance: 0.94)
We offer comprehensive digital marketing services including SEO, social media management, and content creation.

[2] Source: Service Packages (relevance: 0.87)
Our packages range from basic consultation to full-service marketing management.
"""
        print(f"  Formatted Context:\n{formatted_context}")
        print()
        
        print("Step 4: AI agent constructs prompt with context")
        prompt = f"""You are a helpful receptionist for a digital marketing agency.
Use the following knowledge to answer the customer's question.

{formatted_context}

Customer Question: What services do you offer?

Provide a helpful and accurate response based on the knowledge above."""
        
        print(f"  AI Prompt:\n{prompt}")
        print()
        
        print("Step 5: OpenAI generates response using context")
        print('  AI Response: "We offer comprehensive digital marketing services! Our main offerings include:')
        print('  - SEO optimization')
        print('  - Social media management')
        print('  - Content creation')
        print('  We have packages ranging from basic consultation to full-service management.')
        print('  Would you like to learn more about any specific service?"')
        print()
        
        print("✓ Customer gets accurate, knowledge-based response")
        print("✓ AI response is grounded in business information")
        print("✓ Source information available for verification")
        print()

    def demo_tenant_isolation(self) -> Dict[str, Any]:
        """
        Demonstrate tenant isolation in search results.
        
        Critical security feature ensuring businesses only see their own data.
        """
        print("=" * 80)
        print("Demo 5: Tenant Isolation (Requirements 1.3, 1.4)")
        print("=" * 80)
        print("\nScenario: Two businesses with similar knowledge")
        print()
        
        print("Business A (tenant_id: aaa-111):")
        print("  JWT Token: eyJ...tenant_id=aaa-111")
        print('  Query: "pricing"')
        print("  Results: Only documents from Business A")
        print("    - Document: 'Business A Pricing Guide'")
        print("    - Content: 'Our prices start at $199...'")
        print()
        
        print("Business B (tenant_id: bbb-222):")
        print("  JWT Token: eyJ...tenant_id=bbb-222")
        print('  Query: "pricing"')
        print("  Results: Only documents from Business B")
        print("    - Document: 'Business B Price List'")
        print("    - Content: 'Starting from $99...'")
        print()
        
        print("✓ Complete data isolation")
        print("✓ Tenant ID extracted from JWT automatically")
        print("✓ Vector search filtered by tenant_id before similarity calculation")
        print("✓ Impossible for Business A to see Business B's documents")
        print()

    def run_all_demos(self):
        """Run all demonstration scenarios"""
        print("\n" + "=" * 80)
        print("KNOWLEDGE SEARCH API DEMONSTRATIONS")
        print("Task 8.2: Knowledge Retrieval API and Integration")
        print("=" * 80)
        print()
        
        self.demo_basic_search()
        input("Press Enter to continue to next demo...")
        print()
        
        self.demo_custom_parameters()
        input("Press Enter to continue to next demo...")
        print()
        
        self.demo_empty_results()
        input("Press Enter to continue to next demo...")
        print()
        
        self.demo_ai_context_injection()
        input("Press Enter to continue to next demo...")
        print()
        
        self.demo_tenant_isolation()
        
        print("=" * 80)
        print("DEMO COMPLETE")
        print("=" * 80)
        print()
        print("Key Takeaways:")
        print("1. ✓ Simple, intuitive API for knowledge retrieval")
        print("2. ✓ Flexible parameters (top_k, similarity_threshold)")
        print("3. ✓ Graceful handling of empty results (Req 5.6)")
        print("4. ✓ Formatted context ready for AI injection (Req 5.7)")
        print("5. ✓ Complete tenant isolation for security")
        print()
        print("The knowledge search API is ready for integration with:")
        print("- AI agent workflows (Task 15)")
        print("- Dashboard knowledge testing interface (Task 23)")
        print("- Conversation handling systems")
        print()


def main():
    """Run the demonstration"""
    demo = KnowledgeSearchDemo()
    demo.run_all_demos()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n\nDemo interrupted by user")
    except Exception as e:
        print(f"\nDemo error: {e}")
