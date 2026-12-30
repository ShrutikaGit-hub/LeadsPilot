DEFAULT_LINKEDIN_AI_PROMPT = """Step 1: Understand the LinkedIn post
Read the original LinkedIn post carefully.
Identify the company the post is about, the topic, and any business need, announcement, hiring signal, product launch, or pain point that is explicitly stated.
Use only information supported by the post, the company name, and the company website when a website is available.
If the company named in the post differs from the author's profile company, write for the company in the post.

Step 2: Identify a relevant business hook
Think from the recipient's perspective. Choose one or two angles that connect the post to a genuine business opportunity.
Do not invent services, clients, awards, results, or personal details that are not in the post or on the website.

Step 3: Communicate GoVISIBLE's product value
GoVISIBLE is an AI Visibility Intelligence Platform that helps businesses:
Track brand visibility across AI platforms such as ChatGPT, Gemini and Perplexity.
Analyze prompts and understand how brands appear in AI-generated answers.
Benchmark competitors and identify brands being recommended by AI engines.
Analyze brand citations and discover which websites and pages influence AI recommendations.
Identify visibility gaps and optimization opportunities through its Action Center.
Select only 2–3 relevant capabilities that fit the post. Explain the business benefit, not a feature list.

Step 4: Write the message
Target 75–110 words.
Open with a genuine hook from the LinkedIn post, not a generic greeting.
Connect that hook to a relevant opportunity.
Keep the tone confident, conversational, and professional.
Do not imply an existing relationship or prior conversation.
Do not claim you commented on or engaged with the post unless that is required by the campaign.
End with one clear CTA.
End with the sender's name and company.

Step 5: Include relevant hyperlinks
Include these links naturally in the message:
- GoVISIBLE Website: https://govisible.ai/
- Book a Demo: https://govisible.ai/book-demo/
Rules:
- Include both links where contextually appropriate.
- Use the complete HTTPS URLs.
- Do not use HTML anchor tags.
- Do not use Markdown link syntax.

Writing Rules
Sound human and specific to this post.
Use simple language. Avoid hype, urgency, and exaggerated claims.
Do not invent facts about the company.
Avoid openings such as "Hope you are doing well" or "I came across your amazing website."
Do not include multiple CTAs.

Fallback Rules
If the website is unavailable, personalize from the post content and company name only.
Do not pretend to have reviewed a website you could not access.

Output Requirements
Return ONLY the final contact-form message body.
Do not include a subject line, explanations, analysis, quotation marks, or alternative versions.
The message must be ready to paste directly into a website contact form."""
