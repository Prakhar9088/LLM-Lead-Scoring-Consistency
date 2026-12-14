ICP = """Seller: FieldRoute (a fictional company), which sells field service management software: scheduling, dispatching, work orders, technician mobile apps and invoicing for companies that send technicians or crews to customer sites.

Ideal customer profile (ICP):
- Industry: companies whose core business is sending technicians or crews to customer homes or sites to install, maintain, repair, inspect, clean or restore equipment or property. Examples: HVAC and mechanical contractors, plumbing and drain services, electrical and building-systems service, pest control, commercial landscaping, facility maintenance, fire and life-safety inspection and service, elevator maintenance, security system installation and service, and restoration services.
- Size: 50 to 50,000 employees. Below 50 is usually too small for this product. Above 50,000 is a weaker fit, but not a disqualifier.
- Geography: headquartered in the United States or Canada.
- Positive signals: recurring maintenance or service contracts; many branch locations; residential or commercial service customers.
- Disqualifiers: software, internet, financial services, pharmaceutical or media companies; manufacturers or wholesale distributors that mainly make or sell products; retailers; companies headquartered outside the US and Canada."""

SCALE = """Score the company's fit with the ICP on this scale:
1 = Not a fit: clearly outside the ICP or hits a disqualifier.
2 = Weak fit: mostly outside the ICP, with at most a small overlap.
3 = Possible fit: mixed signals; could go either way.
4 = Good fit: matches most of the ICP.
5 = Strong fit: matches the ICP closely on industry, size and geography."""

def company_block(r):
    return f"""Company: {r['company_name']}
Website: {r['website']}
Industry: {r['industry']}
Employees: {r['employee_range']}
Headquarters country: {r['hq_country']}
Description: {r['short_description']}"""

CHAT_SYSTEM = "You score companies for ICP fit. Reply with only one digit from 1 to 5. Do not explain."

def chat_user(r):
    return f"""{ICP}

{SCALE}

Company to score:
{company_block(r)}

Reply with only one digit from 1 to 5."""

JEV_INSTRUCTIONS = f"""{ICP}

How well does this company fit the seller's ideal customer profile (ICP)?"""

JEV_CRITERIA = [
  "Not a fit: clearly outside the ICP or hits a disqualifier.",
  "Weak fit: mostly outside the ICP, with at most a small overlap.",
  "Possible fit: mixed signals; could go either way.",
  "Good fit: matches most of the ICP.",
  "Strong fit: matches the ICP closely on industry, size and geography."
]

def jev_payload(r):
    return {"model":"typesafe/jev-1.14",
            "state":{"company_to_score":{
                "company":r["company_name"],"website":r["website"],"industry":r["industry"],
                "employees":r["employee_range"],"headquarters_country":r["hq_country"],
                "description":r["short_description"]}},
            "questions":{"icp_fit":{"type":"score","instructions":JEV_INSTRUCTIONS,"criteria":JEV_CRITERIA}}}
