from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas
from io import BytesIO
from app.db.models import Project

def generate_project_pdf(project: Project) -> BytesIO:
    buffer = BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4

    # Header
    c.setFont("Helvetica-Bold", 20)
    c.drawString(50, height - 50, f"Booth Layout: {project.title}")
    
    c.setFont("Helvetica", 12)
    c.drawString(50, height - 80, f"Project ID: {project.id}")
    c.drawString(50, height - 95, f"Dimensions: {project.booth_width_cm}x{project.booth_length_cm}x{project.booth_height_cm} cm")
    c.drawString(50, height - 110, f"Lighting: {project.lighting_preset} (Int: {project.light_intensity}, Warm: {project.light_warmth}, Amb: {project.light_ambience})")
    
    # Placeholder for visual/assets
    c.drawString(50, height - 150, "Assets & Preview (placeholder)")
    
    # Estimation
    c.drawString(50, height - 200, f"Estimated Budget: Rp {project.estimated_budget:,}")
    
    c.showPage()
    c.save()
    buffer.seek(0)
    return buffer
